"""Seeded synthetic dataset generator.

Reproducibility: the master seed feeds a ``numpy.random.SeedSequence`` that spawns one
independent stream per concern (infrastructure, vessels, arrivals, productivity noise,
maintenance, yard). Changing, say, the yard parameters therefore leaves the generated
arrivals untouched: a form of common random numbers that will be reused when
scenarios are compared.

All timestamps are rounded to whole minutes. Rounding is monotone, and every resource
boundary is minute-aligned, so rounding can never create an overlap.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from intelligence.domain.enums import MaintenanceType, ResourceType, VisitStatus
from intelligence.domain.records import (
    BerthRec,
    CraneRec,
    MaintenanceRec,
    TerminalDataset,
    VesselRec,
    VisitRec,
    YardZoneRec,
)
from intelligence.synthetic.config import TerminalConfig
from intelligence.synthetic.dispatch import dispatch_fifo
from intelligence.synthetic.yard import generate_yard_events

_NAME_WORDS = (
    "Atlas", "Anfa", "Zephyr", "Orion", "Sirius", "Vega", "Lyra", "Altair", "Nova", "Cygnus",
    "Draco", "Aquila", "Pegasus", "Polaris", "Rigel", "Deneb", "Capella", "Mira", "Electra",
    "Hydra", "Carina", "Corvus", "Lupus", "Norma", "Pavo", "Tucana", "Vela", "Volans", "Ara",
    "Indus",
)  # fmt: skip


class GenerationError(RuntimeError):
    """The configuration cannot produce a consistent dataset (explained in the message)."""


def to_minute(hours: float) -> float:
    """Round an hour value to the nearest whole minute."""
    return round(hours * 60.0) / 60.0


@dataclass(frozen=True)
class _Streams:
    infra: np.random.Generator
    vessels: np.random.Generator
    arrivals: np.random.Generator
    productivity: np.random.Generator
    maintenance: np.random.Generator
    yard: np.random.Generator


def _streams(seed: int) -> _Streams:
    children = np.random.SeedSequence(seed).spawn(6)
    gens = [np.random.default_rng(c) for c in children]
    return _Streams(*gens)


def generate_dataset(config: TerminalConfig) -> TerminalDataset:
    """Generate a complete, internally consistent synthetic dataset from ``config``."""
    rng = _streams(config.seed)
    ds = TerminalDataset(start_time=config.start_time, horizon_h=config.demand.horizon_h)
    ds.berths = [
        BerthRec(
            code=b.code,
            name=b.name,
            length_m=b.length_m,
            depth_m=b.depth_m,
            position_m=b.position_m,
        )
        for b in config.berths
    ]
    ds.cranes = _cranes(config, rng.infra)
    ds.yard_zones = [
        YardZoneRec(
            code=z.code,
            name=z.name,
            capacity=z.capacity,
            initial_occupancy=round(z.capacity * config.yard.initial_occupancy_ratio),
        )
        for z in config.yard.zones
    ]
    ds.vessels, ds.visits = _demand(config, rng.vessels, rng.arrivals)
    ds.maintenance = _maintenance(config, ds, rng.maintenance)

    # Per-visit productivity noise is always drawn (same stream consumption regardless
    # of whether operations are generated).
    noise = _lognormal_noise(rng.productivity, config.cranes.productivity_noise_cv, len(ds.visits))
    noise_by_visit = {v.code: float(n) for v, n in zip(ds.visits, noise, strict=True)}

    if config.operations.include_operations:
        try:
            dispatch_fifo(ds, config, noise_by_visit)
            ds.yard_events = generate_yard_events(ds, config, rng.yard)
        except (ValueError, RuntimeError) as exc:
            raise GenerationError(str(exc)) from exc
    return ds


def _cranes(config: TerminalConfig, rng: np.random.Generator) -> list[CraneRec]:
    pr = config.cranes.productivity_moves_per_hour
    values = rng.uniform(pr.min, pr.max, size=config.cranes.count)
    return [
        CraneRec(
            code=f"QC{i + 1:02d}",
            name=f"Quay crane {i + 1}",
            productivity_moves_per_hour=round(float(v), 1),
        )
        for i, v in enumerate(values)
    ]


def _demand(
    config: TerminalConfig, rng_v: np.random.Generator, rng_a: np.random.Generator
) -> tuple[list[VesselRec], list[VisitRec]]:
    dem = config.demand
    n = dem.effective_visits
    horizon = dem.horizon_h

    # --- vessels -------------------------------------------------------------
    classes = config.vessel_classes
    probs = np.array([c.probability for c in classes], dtype=float)
    class_idx = rng_v.choice(len(classes), size=n, p=probs / probs.sum())
    levels = sorted(dem.priority_probabilities)
    pprobs = np.array([dem.priority_probabilities[p] for p in levels], dtype=float)
    priorities = rng_v.choice(levels, size=n, p=pprobs / pprobs.sum())

    raw_vessels: list[tuple] = []
    for i in range(n):
        spec = classes[int(class_idx[i])]
        length = round(float(rng_v.uniform(spec.length_m.min, spec.length_m.max)), 1)
        beam = round(float(rng_v.uniform(spec.beam_m.min, spec.beam_m.max)), 1)
        draft = round(float(rng_v.uniform(spec.draft_m.min, spec.draft_m.max)), 1)
        teu = int(rng_v.integers(spec.capacity_teu.min, spec.capacity_teu.max + 1))
        moves = int(rng_v.integers(spec.moves_per_call.min, spec.moves_per_call.max + 1))
        share = float(rng_v.uniform(dem.import_share.min, dem.import_share.max))
        imp = round(moves * share)
        raw_vessels.append(
            (spec.vessel_class, length, beam, draft, teu, int(priorities[i]), imp, moves - imp)
        )

    # --- arrivals ------------------------------------------------------------
    if dem.arrival_process == "poisson":
        # A Poisson process conditioned on n events in [0, H] = n sorted uniforms.
        etas = rng_a.uniform(0.0, horizon, size=n)
    else:
        spacing = horizon / n
        etas = (np.arange(n) + 0.5) * spacing + rng_a.uniform(-0.25, 0.25, size=n) * spacing
    if dem.burst_fraction > 0:
        n_burst = round(dem.burst_fraction * n)
        n_centers = max(1, round(n / 10))
        centers = rng_a.uniform(0.0, horizon, size=n_centers)
        chosen = rng_a.choice(n, size=n_burst, replace=False)
        which = rng_a.integers(0, n_centers, size=n_burst)
        offsets = rng_a.normal(0.0, dem.burst_window_h / 4.0, size=n_burst)
        etas[chosen] = centers[which] + offsets
    etas = np.clip(etas, 0.0, horizon)
    etas.sort()
    deviations = rng_a.normal(0.0, dem.eta_deviation_sd_h, size=n)

    vessels: list[VesselRec] = []
    visits: list[VisitRec] = []
    include_ops = config.operations.include_operations
    for i in range(n):
        vclass, length, beam, draft, teu, prio, imp, exp = raw_vessels[i]
        code = f"V{i + 1:04d}"
        vessels.append(
            VesselRec(
                code=code,
                name=f"SYN {_NAME_WORDS[i % len(_NAME_WORDS)]} {i + 1:03d}",
                vessel_class=vclass,
                length_m=length,
                beam_m=beam,
                draft_m=draft,
                capacity_teu=teu,
                priority=prio,
            )
        )
        eta = to_minute(float(etas[i]))
        visit = VisitRec(
            code=f"VIS-{i + 1:04d}",
            vessel_code=code,
            eta_h=eta,
            import_moves=imp,
            export_moves=exp,
        )
        if include_ops:
            visit.ata_h = to_minute(max(0.0, eta + float(deviations[i])))
            visit.status = VisitStatus.ARRIVED
        visits.append(visit)
    return vessels, visits


def _maintenance(
    config: TerminalConfig, ds: TerminalDataset, rng: np.random.Generator
) -> list[MaintenanceRec]:
    mcfg = config.maintenance
    horizon = ds.horizon_h
    events: list[MaintenanceRec] = []
    for crane in ds.cranes:
        planned: list[tuple[float, float]] = []
        if mcfg.planned_interval_days is not None:
            interval = mcfg.planned_interval_days * 24.0
            t = float(rng.uniform(0.0, interval))
            while t < horizon:
                s, e = to_minute(t), to_minute(t + mcfg.planned_duration_h)
                planned.append((s, e))
                events.append(
                    MaintenanceRec(
                        ResourceType.CRANE,
                        crane.code,
                        MaintenanceType.PLANNED_MAINTENANCE,
                        s,
                        e,
                        "Planned preventive maintenance (synthetic)",
                    )
                )
                t += interval
        if mcfg.failure_mtbf_h is not None:
            t = float(rng.exponential(mcfg.failure_mtbf_h))
            while t < horizon:
                duration = max(0.25, float(rng.exponential(mcfg.failure_mttr_h)))
                s, e = to_minute(t), to_minute(t + duration)
                if e > s and not any(s < pe and ps < e for ps, pe in planned):
                    events.append(
                        MaintenanceRec(
                            ResourceType.CRANE,
                            crane.code,
                            MaintenanceType.FAILURE,
                            s,
                            e,
                            "Random breakdown (synthetic, exponential MTBF/MTTR)",
                        )
                    )
                t += duration + float(rng.exponential(mcfg.failure_mtbf_h))
    for closure in mcfg.berth_closures:
        events.append(
            MaintenanceRec(
                ResourceType.BERTH,
                closure.berth_code,
                MaintenanceType.CLOSURE,
                to_minute(closure.start_h),
                to_minute(closure.start_h + closure.duration_h),
                "Berth unavailability (configured disruption)",
            )
        )
    events.sort(key=lambda m: (m.start_h, m.resource_type, m.resource_code))
    return events


def _lognormal_noise(rng: np.random.Generator, cv: float, size: int) -> np.ndarray:
    """Lognormal factors with mean 1 and coefficient of variation ``cv``."""
    if cv == 0:
        return np.ones(size)
    sigma = math.sqrt(math.log(1.0 + cv * cv))
    return rng.lognormal(mean=-sigma * sigma / 2.0, sigma=sigma, size=size)
