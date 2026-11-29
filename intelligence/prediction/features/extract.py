"""Point-in-time feature extraction by replaying a simulation event log.

Prediction time t0 = the vessel's actual arrival. Features are snapshotted when the
replay reaches the vessel's VESSEL_ARRIVAL event, using ONLY:

* events with a smaller sequence number (the terminal state observed so far);
* static information known in advance: the vessel's characteristics, the published
  schedule (ETAs, moves) and *planned* maintenance/closures.

Never used: future events, other vessels' actual arrival/berthing/departure times after t0,
random failures not yet started, the vessel's own berthing time or service time (those
are the labels or derived from them). Leakage-safety is enforced by construction and tested
(truncating the log at t0, or perturbing later events, leaves the features unchanged).
"""

from __future__ import annotations

from collections import deque
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from intelligence.domain.enums import (
    BerthStatus,
    CraneStatus,
    MaintenanceType,
    ResourceType,
    VisitStatus,
)
from intelligence.domain.records import TerminalDataset
from intelligence.domain.rules import berth_fits_vessel, desired_crane_count
from intelligence.simulation.events import EventType, SimEvent

WINDOW_H = 24.0  # look-back / look-ahead window of the aggregate features


@dataclass(frozen=True)
class ReplayContext:
    """Static information available before the episode starts."""

    ds: TerminalDataset
    yard_capacity: int
    yard_initial: int
    length_margin_m: float
    under_keel_clearance_m: float
    min_cranes_per_vessel: int
    max_cranes_per_vessel: int
    crane_spacing_m: float


NUMERIC_FEATURES = [
    # vessel / call (static, known in advance)
    "length_m",
    "draft_m",
    "moves",
    "import_share",
    "priority",
    "compatible_berths",
    "desired_cranes",
    "eta_hour",
    "eta_weekday",
    "arrival_delay_h",
    # terminal state at t0 (observed)
    "queue_length",
    "queue_moves",
    "queue_higher_or_equal_priority",
    "occupied_berths",
    "free_compatible_berths",
    "closed_berths",
    "remaining_moves_at_berths",
    "cranes_down",
    "cranes_idle",
    "yard_occupancy_ratio",
    # recent history (t0-24h, t0]
    "throughput_moves_24h",
    "berth_utilization_24h",
    "arrivals_24h",
    # published schedule (t0, t0+24h]
    "planned_arrivals_24h",
    "planned_moves_24h",
    "planned_maintenance_24h",
]
CATEGORICAL_FEATURES = ["vessel_class"]
FEATURES = NUMERIC_FEATURES + CATEGORICAL_FEATURES


def _overlap(a0: float, a1: float, b0: float, b1: float) -> float:
    return max(0.0, min(a1, b1) - max(a0, b0))


def extract_features(events: Iterable[SimEvent], ctx: ReplayContext) -> dict[str, dict[str, Any]]:
    """Return {visit_code: feature dict} snapshotted at each vessel's arrival."""
    ds = ctx.ds
    vessels = {v.code: v for v in ds.vessels}
    visits = {v.code: v for v in ds.visits if v.status is not VisitStatus.CANCELLED}
    berths = [b for b in ds.berths if b.status is BerthStatus.AVAILABLE]
    n_cranes = sum(1 for c in ds.cranes if c.status is CraneStatus.OPERATIONAL)
    schedule = sorted((v.eta_h, v.code, v.moves) for v in visits.values())
    planned = [
        (m.start_h, m.end_h)
        for m in ds.maintenance
        if m.event_type is MaintenanceType.PLANNED_MAINTENANCE
        or (m.resource_type is ResourceType.BERTH and m.event_type is MaintenanceType.CLOSURE)
    ]

    queue: dict[str, int] = {}  # waiting visit -> priority
    occupants: dict[str, str] = {}  # berth -> visit
    berth_since: dict[str, float] = {}
    berth_history: list[tuple[float, float]] = []  # closed occupations (start, end)
    closed: set[str] = set()
    handled: dict[str, int] = {}
    down: set[str] = set()
    assigned: set[str] = set()
    yard = ctx.yard_initial
    transfers: deque[tuple[float, int]] = deque()
    arrivals: deque[float] = deque()
    out: dict[str, dict[str, Any]] = {}

    def priority(visit: str) -> int:
        return vessels[visits[visit].vessel_code].priority

    for e in sorted(events, key=lambda ev: ev.seq):
        t = e.time_h
        et = e.event_type
        if et is EventType.VESSEL_ARRIVAL and e.visit_code in visits:
            out[e.visit_code] = _snapshot(
                e.visit_code,
                t,
                ctx,
                vessels,
                visits,
                berths,
                schedule,
                planned,
                queue,
                occupants,
                berth_since,
                berth_history,
                closed,
                handled,
                n_cranes,
                down,
                assigned,
                yard,
                transfers,
                arrivals,
                priority,
            )
            arrivals.append(t)
        elif et is EventType.WAITING_FOR_BERTH:
            queue[e.visit_code] = priority(e.visit_code)
        elif et is EventType.BERTHING_START:
            queue.pop(e.visit_code, None)
            occupants[e.berth_code] = e.visit_code
            berth_since[e.berth_code] = t
        elif et is EventType.VESSEL_DEPARTURE:
            if occupants.get(e.berth_code) == e.visit_code:
                berth_history.append((berth_since.pop(e.berth_code), t))
                del occupants[e.berth_code]
        elif et is EventType.BERTH_CLOSED:
            closed.add(e.berth_code)
        elif et is EventType.BERTH_REOPENED:
            closed.discard(e.berth_code)
        elif et is EventType.CRANE_DOWN:
            down.add(e.crane_code)
        elif et is EventType.CRANE_UP:
            down.discard(e.crane_code)
        elif et is EventType.CRANE_ASSIGNED:
            assigned.add(e.crane_code)
        elif et is EventType.CRANE_RELEASED:
            assigned.discard(e.crane_code)
        elif et is EventType.YARD_TRANSFER:
            qty = e.quantity or 0
            handled[e.visit_code] = handled.get(e.visit_code, 0) + qty
            transfers.append((t, qty))
            yard += qty if (e.details or {}).get("direction") == "DISCHARGE" else -qty
        elif et is EventType.GATE_IN:
            yard += e.quantity or 0
        elif et is EventType.GATE_OUT:
            yard -= e.quantity or 0
    return out


def _snapshot(
    code,
    t0,
    ctx,
    vessels,
    visits,
    berths,
    schedule,
    planned,
    queue,
    occupants,
    berth_since,
    berth_history,
    closed,
    handled,
    n_cranes,
    down,
    assigned,
    yard,
    transfers,
    arrivals,
    priority,
) -> dict[str, Any]:
    visit = visits[code]
    vessel = vessels[visit.vessel_code]
    compatible = [
        b.code
        for b in berths
        if berth_fits_vessel(
            berth_length_m=b.length_m,
            berth_depth_m=b.depth_m,
            vessel_length_m=vessel.length_m,
            vessel_draft_m=vessel.draft_m,
            length_margin_m=ctx.length_margin_m,
            under_keel_clearance_m=ctx.under_keel_clearance_m,
        )
    ]
    # window (t0 - 24 h, t0]: prune with the TRUE window start; only the utilisation
    # denominator is clamped to the time elapsed since the episode start.
    start = t0 - WINDOW_H
    lo, hi = max(0.0, start), t0
    window = hi - lo
    while transfers and transfers[0][0] <= start:
        transfers.popleft()
    while arrivals and arrivals[0] <= start:
        arrivals.popleft()
    busy = sum(_overlap(s, e, lo, hi) for s, e in berth_history)
    busy += sum(_overlap(s, hi, lo, hi) for s in berth_since.values())
    eta_dt: datetime = ctx.ds.start_time + timedelta(hours=visit.eta_h)
    return {
        "length_m": vessel.length_m,
        "draft_m": vessel.draft_m,
        "moves": visit.moves,
        "import_share": visit.import_moves / visit.moves if visit.moves else 0.0,
        "priority": vessel.priority,
        "compatible_berths": len(compatible),
        "desired_cranes": min(
            n_cranes,
            desired_crane_count(
                vessel_length_m=vessel.length_m,
                crane_spacing_m=ctx.crane_spacing_m,
                min_cranes=ctx.min_cranes_per_vessel,
                max_cranes=ctx.max_cranes_per_vessel,
            ),
        ),
        "eta_hour": eta_dt.hour + eta_dt.minute / 60.0,
        "eta_weekday": eta_dt.weekday(),
        "arrival_delay_h": t0 - visit.eta_h,
        "queue_length": len(queue),
        "queue_moves": sum(visits[v].moves for v in queue),
        "queue_higher_or_equal_priority": sum(1 for p in queue.values() if p <= vessel.priority),
        "occupied_berths": len(occupants),
        "free_compatible_berths": sum(
            1 for b in compatible if b not in occupants and b not in closed
        ),
        "closed_berths": len(closed),
        "remaining_moves_at_berths": sum(
            max(0, visits[v].moves - handled.get(v, 0)) for v in occupants.values()
        ),
        "cranes_down": len(down),
        "cranes_idle": max(0, n_cranes - len(down) - len(assigned)),
        "yard_occupancy_ratio": yard / ctx.yard_capacity if ctx.yard_capacity else 0.0,
        "throughput_moves_24h": sum(q for _, q in transfers),
        "berth_utilization_24h": busy / (len(berths) * window) if window > 0 and berths else 0.0,
        "arrivals_24h": len(arrivals),
        "planned_arrivals_24h": sum(
            1 for eta, c, _ in schedule if t0 < eta <= t0 + WINDOW_H and c != code
        ),
        "planned_moves_24h": sum(
            m for eta, c, m in schedule if t0 < eta <= t0 + WINDOW_H and c != code
        ),
        "planned_maintenance_24h": sum(1 for s, e in planned if s < t0 + WINDOW_H and e > t0),
        "vessel_class": vessel.vessel_class.value,
    }


def labels_from_events(events: Iterable[SimEvent]) -> dict[str, float]:
    """Waiting time (h) = berth allocation - arrival, for vessels that obtained a berth."""
    arrival: dict[str, float] = {}
    waiting: dict[str, float] = {}
    for e in sorted(events, key=lambda ev: ev.seq):
        if e.event_type is EventType.VESSEL_ARRIVAL:
            arrival[e.visit_code] = e.time_h
        elif e.event_type is EventType.BERTHING_START and e.visit_code in arrival:
            waiting[e.visit_code] = max(0.0, e.time_h - arrival[e.visit_code])
    return waiting
