"""KPI engine: reusable, framework-independent KPI formulas.

All KPIs are computed over the observation window ``[0, T]`` (hours of simulated time).
Time bases are distinguished explicitly:

* **calendar time**   ``T`` per resource;
* **available time**  ``T - unavailable time`` (maintenance, failures, closures) per resource;
* **operating time**  time a resource is actually assigned or occupied.

Undefined values (zero denominators, no completed vessel, …) are returned as ``None``,
never as 0, and ``details.reason`` explains why. Vessels still in the system at ``T``
(incomplete horizon) are excluded from completion-based KPIs and counted separately.
Formulas: see docs/mathematical_models/kpi_definitions.md.
"""

from __future__ import annotations

import statistics
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

WAIT_TOLERANCE_H = 1 / 60  # waits shorter than one minute are treated as "no wait"

Interval = tuple[str, float, float]  # (resource, start_h, end_h)


@dataclass(frozen=True)
class VisitTimes:
    arrival_h: float
    berth_start_h: float | None
    handling_start_h: float | None
    handling_end_h: float | None
    departure_h: float | None
    moves_done: int
    yard_blocked_h: float = 0.0


@dataclass(frozen=True)
class KPIInput:
    window_h: float
    berths: list[str]
    cranes: list[str]
    visits: list[VisitTimes]
    berth_busy: list[Interval]
    berth_unavailable: list[Interval]
    crane_busy: list[Interval]
    crane_unavailable: list[Interval]
    yard_capacity: int
    yard_series: list[tuple[float, int]]  # (time, occupancy) step function
    queue_series: list[tuple[float, int]]  # (time, vessels waiting for a berth)
    congestion_threshold: int = 2


@dataclass(frozen=True)
class KPI:
    metric: str
    value: float | None
    unit: str
    details: dict[str, Any] = field(default_factory=dict)


# --------------------------------------------------------------------------- helpers
def _clip(start: float, end: float, window: float) -> float:
    return max(0.0, min(end, window) - max(start, 0.0))


def _merged_duration(intervals: list[tuple[float, float]], window: float) -> float:
    """Length of the union of intervals clipped to [0, window] (no double counting)."""
    total, cur_s, cur_e = 0.0, None, None
    for s, e in sorted((max(0.0, s), min(e, window)) for s, e in intervals):
        if e <= s:
            continue
        if cur_e is None or s > cur_e:
            if cur_e is not None:
                total += cur_e - cur_s
            cur_s, cur_e = s, e
        else:
            cur_e = max(cur_e, e)
    if cur_e is not None:
        total += cur_e - cur_s
    return total


def _per_resource(
    intervals: list[Interval], resources: list[str], window: float
) -> dict[str, float]:
    by_res: dict[str, list[tuple[float, float]]] = defaultdict(list)
    for r, s, e in intervals:
        by_res[r].append((s, e))
    return {r: _merged_duration(by_res.get(r, []), window) for r in resources}


def time_weighted_mean(series: list[tuple[float, float]], window: float) -> float | None:
    """Mean of a right-continuous step function over [0, window]."""
    if window <= 0 or not series:
        return None
    area = 0.0
    points = sorted(series, key=lambda p: p[0])
    for (t, value), nxt in zip(points, points[1:] + [(window, None)], strict=True):
        area += value * _clip(t, nxt[0], window)
    return area / window


def duration_at_least(series: list[tuple[float, float]], threshold: float, window: float) -> float:
    points = sorted(series, key=lambda p: p[0])
    total = 0.0
    for (t, value), nxt in zip(points, points[1:] + [(window, None)], strict=True):
        if value >= threshold:
            total += _clip(t, nxt[0], window)
    return total


def _ratio(num: float, den: float) -> float | None:
    return None if den <= 0 else num / den


def _mean(values: list[float]) -> float | None:
    return statistics.fmean(values) if values else None


# --------------------------------------------------------------------------- KPIs
def compute_kpis(inp: KPIInput) -> list[KPI]:
    window = inp.window_h
    out: list[KPI] = []

    def add(metric: str, value: float | None, unit: str, **details: Any) -> None:
        if value is None and "reason" not in details:
            details["reason"] = "undefined (zero denominator or no eligible observation)"
        out.append(KPI(metric, None if value is None else round(value, 6), unit, details))

    berthed = [v for v in inp.visits if v.berth_start_h is not None]
    completed = [v for v in inp.visits if v.departure_h is not None]
    waits = [v.berth_start_h - v.arrival_h for v in berthed]  # type: ignore[operator]
    still_waiting = [
        window - v.arrival_h
        for v in inp.visits
        if v.berth_start_h is None and v.arrival_h <= window
    ]

    # ---- vessel flow
    add("vessels_arrived", sum(1 for v in inp.visits if v.arrival_h <= window), "vessels")
    add("vessels_completed", len(completed), "vessels")
    add(
        "vessels_in_system_at_end",
        sum(1 for v in inp.visits if v.arrival_h <= window and v.departure_h is None),
        "vessels",
    )

    # ---- waiting (ATA -> berth allocation)
    add(
        "avg_waiting_time_h",
        _mean(waits),
        "h",
        formula="mean(berth_start - arrival) over berthed vessels",
        n=len(waits),
        censored_still_waiting=len(still_waiting),
    )
    add("max_waiting_time_h", max(waits) if waits else None, "h", n=len(waits))
    add(
        "waiting_vessel_count",
        sum(1 for w in waits if w > WAIT_TOLERANCE_H) + len(still_waiting),
        "vessels",
        formula="berthed vessels that waited > 1 min + vessels still waiting at T",
    )

    # ---- turnaround / service
    turnaround = [v.departure_h - v.arrival_h for v in completed]  # type: ignore[operator]
    service = [
        v.handling_end_h - v.handling_start_h
        for v in completed
        if v.handling_start_h is not None and v.handling_end_h is not None
    ]
    add(
        "avg_turnaround_time_h",
        _mean(turnaround),
        "h",
        formula="mean(departure - arrival), completed vessels",
        n=len(turnaround),
    )
    add("total_turnaround_time_h", sum(turnaround) if turnaround else None, "h", n=len(turnaround))
    add(
        "avg_service_time_h",
        _mean(service),
        "h",
        formula="mean(handling_end - handling_start), completed vessels",
        n=len(service),
    )

    # ---- berths
    nb = len(inp.berths)
    busy_b = _per_resource(inp.berth_busy, inp.berths, window)
    unav_b = _per_resource(inp.berth_unavailable, inp.berths, window)
    busy_total, avail_total = sum(busy_b.values()), nb * window - sum(unav_b.values())
    occ = _ratio(busy_total, nb * window)
    add(
        "berth_occupancy_rate_pct",
        None if occ is None else 100 * occ,
        "%",
        formula="sum(occupied time) / (n_berths x T)",
        time_basis="calendar",
        per_berth_pct={
            b: (round(100 * busy_b[b] / window, 3) if window > 0 else None) for b in inp.berths
        },
    )
    occ_av = _ratio(busy_total, avail_total)
    add(
        "berth_occupancy_available_pct",
        None if occ_av is None else 100 * occ_av,
        "%",
        formula="sum(occupied time) / sum(T - closure time)",
        time_basis="available",
        closure_hours=round(sum(unav_b.values()), 4),
    )

    # ---- cranes
    nc = len(inp.cranes)
    busy_c = _per_resource(inp.crane_busy, inp.cranes, window)
    down_c = _per_resource(inp.crane_unavailable, inp.cranes, window)
    crane_busy_total = sum(busy_c.values())
    crane_avail_total = nc * window - sum(down_c.values())
    util = _ratio(crane_busy_total, crane_avail_total)
    add(
        "crane_utilization_pct",
        None if util is None else 100 * util,
        "%",
        formula="sum(assigned time) / sum(T - downtime)",
        time_basis="available",
        downtime_hours=round(sum(down_c.values()), 4),
        per_crane_pct={
            c: (
                round(100 * busy_c[c] / (window - down_c[c]), 3) if window - down_c[c] > 0 else None
            )
            for c in inp.cranes
        },
    )
    util_cal = _ratio(crane_busy_total, nc * window)
    add(
        "crane_utilization_calendar_pct",
        None if util_cal is None else 100 * util_cal,
        "%",
        formula="sum(assigned time) / (n_cranes x T)",
        time_basis="calendar",
    )

    moves_total = sum(v.moves_done for v in inp.visits)
    add(
        "crane_productivity_moves_per_hour",
        _ratio(moves_total, crane_busy_total),
        "moves/h",
        formula="total moves / sum(crane assigned hours)",
        note="gross: includes interference and time blocked by the yard while assigned",
    )
    service_hours = sum(service)
    moves_completed = sum(v.moves_done for v in completed)
    add(
        "berth_productivity_moves_per_hour",
        _ratio(moves_completed, service_hours),
        "moves/h",
        formula="moves of completed vessels / sum(their handling time)",
    )

    # ---- throughput
    add("throughput_moves", moves_total, "moves", formula="container moves handled in [0, T]")

    # ---- yard
    yard_mean = time_weighted_mean(inp.yard_series, window)
    add(
        "yard_occupancy_avg_pct",
        None
        if yard_mean is None or inp.yard_capacity <= 0
        else 100 * yard_mean / inp.yard_capacity,
        "%",
        formula="time-weighted mean occupancy / capacity",
        capacity=inp.yard_capacity,
    )
    peak = max((o for t, o in inp.yard_series if t <= window), default=None)
    add(
        "yard_occupancy_peak_pct",
        None if peak is None or inp.yard_capacity <= 0 else 100 * peak / inp.yard_capacity,
        "%",
        peak_containers=peak,
    )
    add(
        "yard_blocking_time_h",
        sum(v.yard_blocked_h for v in inp.visits),
        "h",
        formula="sum over vessels of time discharge waited for yard space (downstream blocking)",
    )

    # ---- queue / congestion
    add(
        "avg_queue_length",
        time_weighted_mean(inp.queue_series, window),
        "vessels",
        formula="time-weighted mean number of vessels waiting for a berth",
    )
    add(
        "max_queue_length",
        max((n for t, n in inp.queue_series if t <= window), default=0),
        "vessels",
    )
    add(
        "congestion_duration_h",
        duration_at_least(inp.queue_series, inp.congestion_threshold, window)
        if window > 0
        else None,
        "h",
        formula="time with queue length >= threshold",
        threshold=inp.congestion_threshold,
    )
    add("observation_window_h", window, "h")
    return out
