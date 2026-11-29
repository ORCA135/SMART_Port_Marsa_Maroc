"""Per-bucket time series of a simulation run, computed from its event log.

Each bucket [k*b, (k+1)*b) reports flows (moves handled, arrivals, departures) and
time-weighted averages of step functions (queue length, occupied berths, cranes down),
plus the yard occupancy at the end of the bucket. These are measurements of a simulated run,
not forecasts. The last bucket is truncated at the end of the run (``hours`` is its length).
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from intelligence.simulation.events import EventType, SimEvent


def run_timeseries(
    events: Iterable[SimEvent], yard_initial: int, end_h: float, bucket_h: float = 24.0
) -> list[dict[str, Any]]:
    if bucket_h <= 0:
        raise ValueError("bucket_h must be > 0")
    n = max(1, int(-(-end_h // bucket_h))) if end_h > 0 else 1
    rows = [
        {"bucket": k, "start_h": k * bucket_h, "end_h": min((k + 1) * bucket_h, end_h),
         "moves": 0, "arrivals": 0, "departures": 0, "_queue": 0.0, "_berths": 0.0, "_down": 0.0,
         "max_queue": 0, "yard_occupancy_end": yard_initial}
        for k in range(n)
    ]  # fmt: skip

    queue = berths = down = 0
    yard = yard_initial
    waiting: set[str] = set()
    t_prev = 0.0

    def integrate(t0: float, t1: float) -> None:
        """Add the current step values over [t0, t1) to the buckets they span."""
        if t1 <= t0:
            return
        k = min(int(t0 // bucket_h), n - 1)
        while t0 < t1 and k < n:
            seg_end = min(t1, (k + 1) * bucket_h)
            dt = seg_end - t0
            rows[k]["_queue"] += queue * dt
            rows[k]["_berths"] += berths * dt
            rows[k]["_down"] += down * dt
            t0, k = seg_end, k + 1

    for e in sorted(events, key=lambda ev: ev.seq):
        t = min(e.time_h, end_h)
        integrate(t_prev, t)
        t_prev = max(t_prev, t)
        k = min(int(t // bucket_h), n - 1)
        et = e.event_type
        if et is EventType.VESSEL_ARRIVAL:
            rows[k]["arrivals"] += 1
        elif et is EventType.WAITING_FOR_BERTH:
            queue += 1
            waiting.add(e.visit_code or "")
        elif et is EventType.BERTHING_START:
            if e.visit_code in waiting:
                waiting.discard(e.visit_code)
                queue -= 1
            berths += 1
        elif et is EventType.VESSEL_DEPARTURE:
            berths -= 1
            rows[k]["departures"] += 1
        elif et is EventType.CRANE_DOWN:
            down += 1
        elif et is EventType.CRANE_UP:
            down -= 1
        elif et is EventType.YARD_TRANSFER:
            qty = e.quantity or 0
            rows[k]["moves"] += qty
            yard += qty if (e.details or {}).get("direction") == "DISCHARGE" else -qty
        elif et is EventType.GATE_IN:
            yard += e.quantity or 0
        elif et is EventType.GATE_OUT:
            yard -= e.quantity or 0
        rows[k]["max_queue"] = max(rows[k]["max_queue"], queue)
        rows[k]["yard_occupancy_end"] = yard
        for later in rows[k + 1 :]:  # carried forward until a later event updates it
            later["yard_occupancy_end"] = yard
    integrate(t_prev, end_h)

    out = []
    for r in rows:
        hours = r["end_h"] - r["start_h"]
        out.append(
            {
                "bucket": r["bucket"],
                "start_h": round(r["start_h"], 6),
                "end_h": round(r["end_h"], 6),
                "hours": round(hours, 6),
                "moves": r["moves"],
                "arrivals": r["arrivals"],
                "departures": r["departures"],
                "avg_queue": round(r["_queue"] / hours, 6) if hours > 0 else None,
                "max_queue": r["max_queue"],
                "avg_berths_occupied": round(r["_berths"] / hours, 6) if hours > 0 else None,
                "avg_cranes_down": round(r["_down"] / hours, 6) if hours > 0 else None,
                "yard_occupancy_end": r["yard_occupancy_end"],
            }
        )
    return out
