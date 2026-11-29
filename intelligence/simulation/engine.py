"""TerminalSimulation: builds a fresh SimPy model from a dataset and runs it.

Isolation: every run creates its own Environment, resources, random generators and
event log. Nothing is shared between runs, and the input dataset is never mutated.

Reproducibility: ``numpy.random.SeedSequence(seed)`` spawns independent streams for
arrivals, productivity noise and stochastic failures. Yard dwell and lead times use one
stream *per visit*, so they do not depend on event order. Two strategies run with the same
seed therefore see the same arrivals, noise and land-side times (common random numbers).
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Generator

import numpy as np
import simpy

from intelligence.domain.enums import (
    BerthStatus,
    CraneStatus,
    MaintenanceType,
    ResourceType,
    VisitStatus,
    YardZoneStatus,
)
from intelligence.domain.records import TerminalDataset
from intelligence.domain.rules import berth_fits_vessel, crane_efficiency, desired_crane_count
from intelligence.simulation import MODEL_VERSION
from intelligence.simulation.config import ArrivalMode, SimulationConfig, Strategy
from intelligence.simulation.entities.vessel import SimVessel
from intelligence.simulation.events import EventLog, EventType
from intelligence.simulation.processes.vessel import vessel_process
from intelligence.simulation.resources.berths import BerthDispatcher
from intelligence.simulation.resources.cranes import CranePool
from intelligence.simulation.resources.yard import Yard
from intelligence.simulation.results import (
    ResourceInterval,
    SimulationResult,
    VisitOutcome,
    round_largest_remainder,
)

_STREAM_YARD = 7  # salt for the per-visit yard random streams


class SimulationInputError(ValueError):
    """The dataset cannot be simulated (explained in the message)."""


def _split_even(total: int, parts: int) -> list[int]:
    base, rem = divmod(total, parts)
    return [base + (1 if i < rem else 0) for i in range(parts)]


def _lognormal(rng: np.random.Generator, cv: float, size: int) -> np.ndarray:
    if cv == 0:
        return np.ones(size)
    sigma = math.sqrt(math.log(1.0 + cv * cv))
    return rng.lognormal(-sigma * sigma / 2.0, sigma, size)


def _merge(windows: list[tuple[float, float, str]]) -> list[tuple[float, float, str]]:
    merged: list[tuple[float, float, str]] = []
    for s, e, k in sorted(windows):
        if merged and s <= merged[-1][1]:
            ps, pe, pk = merged[-1]
            merged[-1] = (ps, max(pe, e), pk)
        else:
            merged.append((s, e, k))
    return merged


class TerminalSimulation:
    def __init__(self, ds: TerminalDataset, cfg: SimulationConfig) -> None:
        self.ds, self.cfg = ds, cfg
        streams = [np.random.default_rng(s) for s in np.random.SeedSequence(cfg.seed).spawn(3)]
        self.rng_arrival, self.rng_productivity, self.rng_failure = streams

        self.env = simpy.Environment()
        self.log = EventLog()
        self.queue_series: list[tuple[float, int]] = [(0.0, 0)]
        self.berth_recs = [b for b in ds.berths if b.status is BerthStatus.AVAILABLE]
        self.crane_recs = [c for c in ds.cranes if c.status is CraneStatus.OPERATIONAL]
        self.capacity = cfg.yard_capacity or sum(
            z.capacity for z in ds.yard_zones if z.status is YardZoneStatus.ACTIVE
        )
        self._preflight()

        self.vessels = self._build_vessels()
        self.plan_steps = {p.visit_code: p for p in cfg.plan} if cfg.plan is not None else None
        plan_ranks = self._plan_ranks()
        key = self._order_key
        self.berths = BerthDispatcher(
            self.env,
            self.log,
            self.berth_recs,
            length_margin_m=cfg.length_margin_m,
            under_keel_clearance_m=cfg.under_keel_clearance_m,
            order_key=key,
            expected_occupation_h=self._expected_occupation,
            on_queue_change=lambda t, n: self.queue_series.append((t, n)),
            plan=plan_ranks,
        )
        self.cranes = CranePool(
            self.env,
            self.log,
            self.crane_recs,
            key,
            preferred=(
                (lambda v: tuple(self.plan_steps[v.visit_code].cranes))
                if self.plan_steps is not None
                else None
            ),
        )
        self.yard = Yard(self.env, self.capacity, cfg.allow_yard_overflow)
        unfit = [v.visit_code for v in self.vessels if not self.berths.fits_any(v)]
        if unfit:
            raise SimulationInputError(
                f"{len(unfit)} visit(s) fit no available berth with the safety margins: "
                + ", ".join(unfit[:10])
            )
        self.max_time = cfg.max_time_h or max(3.0 * ds.horizon_h, 24.0)
        self.done = self.env.event()
        self.ended_by: str | None = None
        self._departed = 0

    # ------------------------------------------------------------------ setup
    def _preflight(self) -> None:
        if not self.berth_recs:
            raise SimulationInputError("no AVAILABLE berth in the dataset")
        if len(self.crane_recs) < self.cfg.min_cranes_per_vessel:
            raise SimulationInputError(
                f"{len(self.crane_recs)} OPERATIONAL crane(s) < minimum per vessel "
                f"({self.cfg.min_cranes_per_vessel})"
            )
        if self.capacity <= 0:
            raise SimulationInputError("yard capacity must be > 0 (no ACTIVE yard zone?)")

    def _plan_ranks(self) -> dict[str, tuple[str, int]] | None:
        """Validate the plan against this dataset and rank visits per berth."""
        if self.plan_steps is None:
            return None
        visits = {v.visit_code for v in self.vessels}
        missing = sorted(visits - set(self.plan_steps))
        extra = sorted(set(self.plan_steps) - visits)
        if missing or extra:
            raise SimulationInputError(
                f"the plan does not match the dataset's visits (missing: {missing[:5]}, "
                f"unknown: {extra[:5]})"
            )
        berths = {b.code: b for b in self.berth_recs}
        by_visit = {v.visit_code: v for v in self.vessels}
        ranks: dict[str, tuple[str, int]] = {}
        for code in sorted(berths):
            steps = sorted(
                (p for p in self.plan_steps.values() if p.berth_code == code),
                key=lambda p: (p.berth_start_h, by_visit[p.visit_code].order),
            )
            for i, p in enumerate(steps):
                ranks[p.visit_code] = (code, i)
        unknown = sorted({p.berth_code for p in self.plan_steps.values()} - set(berths))
        if unknown:
            raise SimulationInputError(f"the plan uses berths that are not AVAILABLE: {unknown}")
        for p in self.plan_steps.values():
            berth, vessel = berths[p.berth_code], by_visit[p.visit_code]
            if not berth_fits_vessel(
                berth_length_m=berth.length_m,
                berth_depth_m=berth.depth_m,
                vessel_length_m=vessel.length_m,
                vessel_draft_m=vessel.draft_m,
                length_margin_m=self.cfg.length_margin_m,
                under_keel_clearance_m=self.cfg.under_keel_clearance_m,
            ):
                raise SimulationInputError(
                    f"{p.visit_code} does not fit planned berth {p.berth_code}"
                )
        return ranks

    def _build_vessels(self) -> list[SimVessel]:
        vessels = {v.code: v for v in self.ds.vessels}
        visits = sorted(
            (v for v in self.ds.visits if v.status is not VisitStatus.CANCELLED),
            key=lambda v: v.code,
        )
        n = len(visits)
        arrival_noise = self.rng_arrival.normal(0.0, self.cfg.arrival_noise_sd_h, n)
        noise = _lognormal(self.rng_productivity, self.cfg.productivity_noise_cv, n)
        out: list[SimVessel] = []
        for i, visit in enumerate(visits):
            mode = self.cfg.arrival_mode
            if mode is ArrivalMode.ACTUAL and visit.ata_h is not None:
                arrival = visit.ata_h
            elif mode is ArrivalMode.SCHEDULED_WITH_NOISE:
                arrival = visit.eta_h + float(arrival_noise[i])
            else:
                arrival = visit.eta_h
            vessel = vessels[visit.vessel_code]
            out.append(
                SimVessel(
                    visit_code=visit.code,
                    vessel_code=vessel.code,
                    length_m=vessel.length_m,
                    draft_m=vessel.draft_m,
                    priority=vessel.priority,
                    import_moves=visit.import_moves,
                    export_moves=visit.export_moves,
                    eta_h=visit.eta_h,
                    arrival_h=max(0.0, arrival),
                    noise=float(noise[i]),
                    order=i,
                )
            )
        return out

    def _order_key(self, v: SimVessel) -> tuple:
        if self.plan_steps is not None:
            return (self.plan_steps[v.visit_code].berth_start_h, v.order)
        if self.cfg.strategy is Strategy.PRIORITY:
            return (v.priority, v.arrival_h, v.order)
        return (v.arrival_h, v.order)

    def desired_cranes(self, v: SimVessel) -> int:
        if self.plan_steps is not None:
            return min(len(self.crane_recs), self.plan_steps[v.visit_code].n_cranes)
        return min(
            len(self.crane_recs),
            desired_crane_count(
                vessel_length_m=v.length_m,
                crane_spacing_m=self.cfg.crane_spacing_m,
                min_cranes=self.cfg.min_cranes_per_vessel,
                max_cranes=self.cfg.max_cranes_per_vessel,
            ),
        )

    def handling_rate(self, v: SimVessel) -> float:
        return (
            sum(self.cranes.productivity(c) for c in v.cranes)
            * crane_efficiency(len(v.cranes), self.cfg.efficiency_by_crane_count)
            * self.cfg.productivity_multiplier
            * v.noise
        )

    def _expected_occupation(self, v: SimVessel) -> float:
        if self.plan_steps is not None and self.plan_steps[v.visit_code].occupation_h:
            return self.plan_steps[v.visit_code].occupation_h
        k = self.desired_cranes(v)
        rate = (
            k
            * self.cranes.mean_productivity
            * crane_efficiency(k, self.cfg.efficiency_by_crane_count)
            * self.cfg.productivity_multiplier
        )
        return self.cfg.berthing_duration_h + v.moves / rate + self.cfg.unberthing_duration_h

    def _visit_rng(self, v: SimVessel) -> np.random.Generator:
        return np.random.default_rng([self.cfg.seed, _STREAM_YARD, v.order])

    # ------------------------------------------------------------------ processes
    def import_gate_out(self, v: SimVessel, quantity: int) -> Generator:
        dwell_rng = self._dwell_rngs[v.visit_code]
        d = self.cfg.import_dwell_days
        yield self.env.timeout(float(dwell_rng.uniform(d.min, d.max)) * 24.0)
        self.yard.remove(quantity, "GATE_OUT")
        self.log.add(self.env.now, EventType.GATE_OUT, visit=v.visit_code, quantity=quantity)

    def _export_gate_in(self, v: SimVessel, at: float, quantity: int) -> Generator:
        yield self.env.timeout(at)
        reservation = self.yard.reserve(quantity)
        if not reservation.triggered:
            self.log.add(self.env.now, EventType.GATE_IN_BLOCKED, visit=v.visit_code,
                         quantity=quantity)  # fmt: skip
            yield reservation
        self.yard.commit_in(quantity, quantity, "GATE_IN")
        self.yard.add_export(v.visit_code, quantity)
        self.log.add(self.env.now, EventType.GATE_IN, visit=v.visit_code, quantity=quantity)

    def _backlog_gate_out(self, backlog: int) -> Generator:
        days = max(1, math.ceil(self.cfg.initial_clearance_days))
        step = self.cfg.initial_clearance_days * 24.0 / days
        for qty in _split_even(backlog, days):
            yield self.env.timeout(step)
            if qty:
                self.yard.remove(qty, "GATE_OUT")
                self.log.add(self.env.now, EventType.GATE_OUT, quantity=qty, lot="INITIAL_BACKLOG")

    def _crane_downtime(self, code: str, start: float, end: float, kind: str) -> Generator:
        yield self.env.timeout(start)
        self.cranes.go_down(code, kind)
        yield self.env.timeout(end - start)
        self.cranes.go_up(code)

    def _berth_closure(self, code: str, start: float, end: float) -> Generator:
        yield self.env.timeout(start)
        self.berths.close(code)
        yield self.env.timeout(end - start)
        self.berths.reopen(code)

    def _cutoff(self) -> Generator:
        yield self.env.timeout(self.max_time)
        self._finish("cutoff")

    def vessel_departed(self) -> None:
        self._departed += 1
        if self._departed == len(self.vessels):
            self._finish("completed")

    def _finish(self, reason: str) -> None:
        if not self.done.triggered:
            self.ended_by = reason
            self.done.succeed()

    # ------------------------------------------------------------------ wiring
    def _schedule(self) -> None:
        cfg = self.cfg
        crane_codes = {c.code for c in self.crane_recs}
        berth_codes = {b.code for b in self.berth_recs}
        windows: dict[str, list[tuple[float, float, str]]] = defaultdict(list)
        if cfg.use_dataset_downtime:
            for m in self.ds.maintenance:
                if m.resource_type is ResourceType.CRANE and m.resource_code in crane_codes:
                    windows[m.resource_code].append((m.start_h, m.end_h, m.event_type.value))
                elif m.resource_type is ResourceType.BERTH and m.resource_code in berth_codes:
                    self.berths.berths[m.resource_code].closures.append((m.start_h, m.end_h))
        if cfg.failure_mtbf_h is not None:
            for code in sorted(crane_codes):
                t = float(self.rng_failure.exponential(cfg.failure_mtbf_h))
                while t < self.max_time:
                    repair = max(0.25, float(self.rng_failure.exponential(cfg.failure_mttr_h)))
                    windows[code].append((t, t + repair, MaintenanceType.FAILURE.value))
                    t += repair + float(self.rng_failure.exponential(cfg.failure_mtbf_h))
        for code in sorted(windows):
            for s, e, kind in _merge(windows[code]):
                self.env.process(self._crane_downtime(code, s, e, kind))
        for code in sorted(berth_codes):
            state = self.berths.berths[code]
            state.closures = [(s, e) for s, e, _ in _merge([(s, e, "") for s, e in state.closures])]
            for s, e in state.closures:
                self.env.process(self._berth_closure(code, s, e))

        # Land side: initial backlog, export gate-ins (pre-positioned if before t=0).
        backlog = round(cfg.initial_backlog_ratio * self.capacity)
        prepositioned = 0
        self._dwell_rngs = {}
        for v in self.vessels:
            rng = self._visit_rng(v)
            lead = cfg.export_lead_days
            leads = sorted(rng.uniform(lead.min, lead.max, cfg.gate_batches_per_lot), reverse=True)
            self._dwell_rngs[v.visit_code] = rng
            for lead_days, qty in zip(
                leads, _split_even(v.export_moves, cfg.gate_batches_per_lot), strict=True
            ):
                if not qty:
                    continue
                at = v.eta_h - float(lead_days) * 24.0
                if at <= 0:
                    prepositioned += qty
                    self.yard.add_export(v.visit_code, qty)
                else:
                    self.env.process(self._export_gate_in(v, at, qty))
        self.yard.set_initial(backlog + prepositioned)
        if backlog:
            self.env.process(self._backlog_gate_out(backlog))

        for v in self.vessels:
            self.env.process(vessel_process(self, v))
        self.env.process(self._cutoff())
        if not self.vessels:
            self._finish("completed")

    # ------------------------------------------------------------------ run
    def run(self) -> SimulationResult:
        self._schedule()
        self.env.run(until=self.done)
        end = self.env.now
        self.log.add(end, EventType.SIMULATION_END, reason=self.ended_by,
                     departed=self._departed, vessels=len(self.vessels))  # fmt: skip
        return self._collect(end)

    def _collect(self, end: float) -> SimulationResult:
        # Close what is still open at the end of the run (incomplete horizon).
        crane_intervals = list(self.cranes.intervals)
        for _code, interval in sorted(self.cranes.open_intervals.items()):
            if end > interval.start_h:
                interval.end_h = end
                crane_intervals.append(interval)
        self.cranes.close_open_downtime()
        occupations = list(self.berths.occupations)
        for code, state in sorted(self.berths.berths.items()):
            if state.occupant is not None and state.occupied_since is not None:
                occupations.append((code, state.occupant.visit_code, state.occupied_since, end))

        by_visit: dict[str, list] = defaultdict(list)
        for interval in crane_intervals:
            by_visit[interval.visit_code].append(interval)
        assignments: list[ResourceInterval] = []
        done = {v.visit_code: v.moves_done for v in self.vessels}
        for visit_code in sorted(by_visit):
            ivs = sorted(by_visit[visit_code], key=lambda i: (i.start_h, i.crane_code))
            moves = round_largest_remainder([i.moves for i in ivs], done[visit_code])
            assignments += [
                ResourceInterval(i.crane_code, i.start_h, i.end_h, visit_code, m, i.reason_end)
                for i, m in zip(ivs, moves, strict=True)
            ]

        closures = [
            ResourceInterval(code, s, min(e, end), kind="CLOSURE")
            for code, state in sorted(self.berths.berths.items())
            for s, e in state.closures
            if s < end
        ]
        return SimulationResult(
            config=self.cfg,
            model_version=MODEL_VERSION,
            end_h=end,
            ended_by=self.ended_by or "completed",
            berth_codes=[b.code for b in sorted(self.berth_recs, key=lambda b: b.code)],
            crane_codes=[c.code for c in sorted(self.crane_recs, key=lambda c: c.code)],
            visits=[VisitOutcome.from_vessel(v) for v in self.vessels],
            berth_occupations=[ResourceInterval(b, s, e, v) for b, v, s, e in occupations],
            crane_assignments=assignments,
            crane_downtime=[
                ResourceInterval(c, s, e, kind=k) for c, s, e, k in self.cranes.downtime
            ],
            berth_closures=closures,
            closure_overruns=list(self.berths.closure_overruns),
            yard_capacity=self.capacity,
            yard_initial=self.yard.initial,
            yard_series=list(self.yard.series),
            yard_inflow=dict(self.yard.inflow),
            yard_outflow=dict(self.yard.outflow),
            yard_final=self.yard.occupancy,
            queue_series=list(self.queue_series),
            events=list(self.log.events),
        )


def simulate(ds: TerminalDataset, cfg: SimulationConfig) -> SimulationResult:
    """Run one isolated, reproducible simulation."""
    return TerminalSimulation(ds, cfg).run()
