"""Greedy FIFO dispatcher that builds a *synthetic operations log*.

Purpose: give generated datasets internally consistent berthing times, crane
assignments, handling durations and departures (e.g. as ML training history).
It is NOT the optimiser (Milestone 4) nor the SimPy simulation (Milestone 3).

Rules:
* Visits are served in order of actual arrival (FIFO), regardless of priority.
* The vessel takes the compatible berth (length/draft safety margins) that frees up
  first; ties go to the smallest suitable berth (best fit).
* Discrete berths: one vessel per berth at a time; mooring position = berth start.
* Cranes are chosen among operational cranes that are idle and not under maintenance
  or failure, preferring the most productive. Their number is
  ``clamp(floor(length / crane_spacing), min, max)`` when enough cranes are free.
  Fewer cranes are accepted down to the configured minimum; below it the vessel waits.
* A crane is never assigned across one of its downtime windows. Downtime is treated
  as known in advance (simplification: mid-operation breakdowns are handled by the
  SimPy model, not by this log generator).
* A berth is never occupied during one of its closure windows.
* Cranes stay with the vessel for the whole handling window (no re-allocation).
"""

from __future__ import annotations

from collections import defaultdict

from intelligence.domain.enums import (
    BerthStatus,
    CraneStatus,
    ResourceType,
    VisitStatus,
)
from intelligence.domain.records import (
    BerthAssignmentRec,
    CraneAssignmentRec,
    TerminalDataset,
)
from intelligence.domain.rules import (
    berth_fits_vessel,
    desired_crane_count,
    handling_duration_h,
    intervals_overlap,
)
from intelligence.synthetic.config import TerminalConfig

MAX_ITERATIONS = 100_000


def _to_minute(hours: float) -> float:
    return round(hours * 60.0) / 60.0


def _skip_windows(t: float, windows: list[tuple[float, float]]) -> float:
    """Move ``t`` forward until it is not inside any [start, end) window."""
    moved = True
    while moved:
        moved = False
        for s, e in windows:
            if s <= t < e:
                t, moved = e, True
    return t


def _split_moves(moves: int, weights: list[float]) -> list[int]:
    """Split integer ``moves`` proportionally to ``weights`` (largest remainder)."""
    total = sum(weights)
    raw = [moves * w / total for w in weights]
    base = [int(x) for x in raw]
    remainder = moves - sum(base)
    order = sorted(range(len(raw)), key=lambda i: (-(raw[i] - base[i]), i))
    for i in order[:remainder]:
        base[i] += 1
    return base


def dispatch_fifo(ds: TerminalDataset, config: TerminalConfig, noise: dict[str, float]) -> None:
    """Fill visit timestamps and berth/crane assignments in ``ds`` (in place)."""
    ops = config.operations
    ccfg = config.cranes
    safety = config.safety

    berths = [b for b in ds.berths if b.status is BerthStatus.AVAILABLE]
    cranes = [c for c in ds.cranes if c.status is CraneStatus.OPERATIONAL]
    if len(cranes) < ccfg.min_cranes_per_vessel:
        raise RuntimeError("not enough operational cranes for the minimum per vessel")
    prod = {c.code: c.productivity_moves_per_hour for c in cranes}

    crane_down: dict[str, list[tuple[float, float]]] = defaultdict(list)
    berth_down: dict[str, list[tuple[float, float]]] = defaultdict(list)
    for m in ds.maintenance:
        target = crane_down if m.resource_type is ResourceType.CRANE else berth_down
        target[m.resource_code].append((m.start_h, m.end_h))
    for windows in (*crane_down.values(), *berth_down.values()):
        windows.sort()

    berth_free = {b.code: 0.0 for b in berths}
    crane_free = {c.code: 0.0 for c in cranes}
    vessels = {v.code: v for v in ds.vessels}

    def in_downtime(code: str, t: float) -> bool:
        return any(s <= t < e for s, e in crane_down[code])

    def next_down_start(code: str, t: float) -> float:
        return min((s for s, _ in crane_down[code] if s >= t), default=float("inf"))

    for visit in sorted(ds.visits, key=lambda v: (v.ata_h, v.code)):
        assert visit.ata_h is not None
        vessel = vessels[visit.vessel_code]
        compatible = [
            b
            for b in berths
            if berth_fits_vessel(
                berth_length_m=b.length_m,
                berth_depth_m=b.depth_m,
                vessel_length_m=vessel.length_m,
                vessel_draft_m=vessel.draft_m,
                length_margin_m=safety.length_margin_m,
                under_keel_clearance_m=safety.under_keel_clearance_m,
            )
        ]
        if not compatible:
            raise RuntimeError(f"vessel {vessel.code} fits no available berth")
        desired = min(
            len(cranes),
            desired_crane_count(
                vessel_length_m=vessel.length_m,
                crane_spacing_m=ccfg.crane_spacing_m,
                min_cranes=ccfg.min_cranes_per_vessel,
                max_cranes=ccfg.max_cranes_per_vessel,
            ),
        )
        t = visit.ata_h
        not_before = {b.code: 0.0 for b in compatible}

        for _ in range(MAX_ITERATIONS):
            # 1. berth that frees up first (closures skipped), best fit on ties
            options = []
            for b in compatible:
                s = max(t, berth_free[b.code], not_before[b.code])
                s = _skip_windows(s, berth_down[b.code])
                options.append((s, b.length_m, b.code, b))
            start, _, _, berth = min(options)
            hs = start + ops.berthing_duration_h

            # 2. cranes idle and up at handling start, most productive first
            pool = sorted(
                (
                    c.code
                    for c in cranes
                    if crane_free[c.code] <= hs and not in_downtime(c.code, hs)
                ),
                key=lambda code: (-prod[code], code),
            )
            chosen: list[str] = []
            he = hs
            while len(pool) >= ccfg.min_cranes_per_vessel:
                chosen = pool[:desired]
                he = hs + handling_duration_h(
                    moves=visit.moves,
                    crane_productivities=[prod[c] for c in chosen],
                    efficiency_by_count=ccfg.efficiency_by_crane_count,
                    productivity_multiplier=ccfg.productivity_multiplier,
                    noise_factor=noise[visit.code],
                )
                conflicting = [c for c in chosen if next_down_start(c, hs) < he]
                if not conflicting:
                    break
                pool = [c for c in pool if c not in conflicting]
                chosen = []

            if len(chosen) < ccfg.min_cranes_per_vessel:
                # wait at anchorage for the next crane-related event
                events = [crane_free[c] for c in crane_free if crane_free[c] > hs]
                events += [e for w in crane_down.values() for _, e in w if e > hs]
                if not events:
                    raise RuntimeError(f"no crane can ever serve visit {visit.code}")
                t = max(t, min(events) - ops.berthing_duration_h)
                if t <= start:  # guarantee progress
                    t = min(events)
                continue

            departure = he + ops.unberthing_duration_h
            clash = [
                e for s, e in berth_down[berth.code] if intervals_overlap(start, departure, s, e)
            ]
            if clash:
                not_before[berth.code] = max(clash)
                continue

            s_r, hs_r, he_r, dep_r = (_to_minute(x) for x in (start, hs, he, departure))
            visit.berthing_h, visit.handling_start_h = s_r, hs_r
            visit.handling_end_h, visit.departure_h = he_r, dep_r
            visit.status = VisitStatus.DEPARTED
            berth_free[berth.code] = dep_r
            ds.berth_assignments.append(
                BerthAssignmentRec(visit.code, berth.code, s_r, dep_r, position_m=berth.position_m)
            )
            for code, moves in zip(
                chosen, _split_moves(visit.moves, [prod[c] for c in chosen]), strict=True
            ):
                crane_free[code] = he_r
                ds.crane_assignments.append(CraneAssignmentRec(visit.code, code, hs_r, he_r, moves))
            break
        else:  # pragma: no cover - defensive
            raise RuntimeError(f"dispatch did not converge for visit {visit.code}")
