"""FIFO and PRIORITY dispatching baselines (heuristics, never claimed optimal).

A vessel's earliest feasible start is searched over event times (arrival, ends of berth
occupations/closures, ends of crane work/downtime). At each candidate time the compatible
berths are tried smallest first, and the largest admissible crane set is tried first among
the most productive idle cranes. A combination is accepted when the berth and every
selected crane stay free for the whole occupation.
"""

from __future__ import annotations

import heapq

from intelligence.optimization.plan import Plan, VesselPlan
from intelligence.optimization.problem import PCrane, Problem, PVessel


def _free(busy: list[tuple[int, int]], start: int, end: int) -> bool:
    """True when [start, end) overlaps no busy interval (an empty interval occupies nothing)."""
    if end <= start:
        return True
    return all(not (s < end and start < e) for s, e in busy)


def _select_cranes(
    problem: Problem, v: PVessel, hs: int, crane_busy: dict[str, list[tuple[int, int]]], q: int
) -> tuple[list[PCrane], int] | None:
    pool = [c for c in problem.cranes if _free(crane_busy[c.code], hs, hs + 1)]
    pool.sort(key=lambda c: (-c.productivity, c.code))
    while len(pool) >= q:
        chosen = pool[:q]
        p = problem.handling_slots(v, chosen)
        blocked = [c for c in chosen if not _free(crane_busy[c.code], hs, hs + p)]
        if not blocked:
            return chosen, p
        pool = [c for c in pool if c not in blocked]
    return None


def _earliest(
    problem: Problem,
    v: PVessel,
    berth_busy: dict[str, list[tuple[int, int]]],
    crane_busy: dict[str, list[tuple[int, int]]],
    berth_order: list,
) -> VesselPlan:
    sigma, upsilon = problem.sigma, problem.upsilon
    a = v.arrival_slot
    ends = [e for spans in berth_busy.values() for _, e in spans]
    crane_ends = [e for spans in crane_busy.values() for _, e in spans]
    ends += [e - sigma for e in crane_ends]
    latest = max([a, *ends, *crane_ends])
    for s in sorted({a, latest, *(t for t in ends if t > a)}):
        hs = s + sigma
        for berth in berth_order:
            if berth.code not in v.berths:
                continue
            for q in range(v.q_max, v.q_min - 1, -1):
                selection = _select_cranes(problem, v, hs, crane_busy, q)
                if selection is None:
                    continue
                cranes, p = selection
                if _free(berth_busy[berth.code], s, hs + p + upsilon):
                    return VesselPlan(
                        v.code,
                        berth.code,
                        s,
                        p,
                        len(cranes),
                        tuple(sorted(c.code for c in cranes)),
                        sigma,
                        upsilon,
                    )
    raise RuntimeError(f"no feasible slot found for {v.code}")  # pragma: no cover


def list_schedule(problem: Problem, strategy: str) -> Plan:
    """Non-delay dispatching: repeatedly commit the vessel that can start earliest.

    Ties (vessels able to start at the same slot) are broken by arrival (FIFO) or by
    priority then arrival (PRIORITY). A berth is therefore never kept idle for a vessel
    that has not arrived yet: the same online rule as the simulation's dispatcher.
    Earliest starts only increase as resources are reserved, so a lazy priority queue
    (re-evaluate the head, re-insert when stale) is exact.
    """
    if strategy not in ("FIFO", "PRIORITY"):
        raise ValueError(f"unknown strategy {strategy}")
    for v in problem.vessels:
        if not v.berths:
            raise ValueError(f"{v.code} fits no berth (run prechecks first)")
    berth_busy = {b.code: list(b.closures) for b in problem.berths}
    crane_busy = {c.code: list(c.downtime) for c in problem.cranes}
    berth_order = sorted(problem.berths, key=lambda b: (b.length_m, b.depth_m, b.code))

    def tie(v: PVessel) -> tuple:
        if strategy == "PRIORITY":
            return (v.priority, v.arrival_h, v.code)
        return (v.arrival_h, v.code)

    heap = []
    for v in problem.vessels:
        cand = _earliest(problem, v, berth_busy, crane_busy, berth_order)
        heapq.heappush(heap, (cand.start_slot, tie(v), v.code, v, cand))
    plans: list[VesselPlan] = []
    while heap:
        start, key, code, v, cand = heapq.heappop(heap)
        fresh = _earliest(problem, v, berth_busy, crane_busy, berth_order)
        if fresh != cand:
            heapq.heappush(heap, (fresh.start_slot, key, code, v, fresh))
            continue
        plans.append(fresh)
        berth_busy[fresh.berth_code].append((fresh.start_slot, fresh.departure))
        for c in fresh.cranes:
            crane_busy[c].append((fresh.handling_start, fresh.handling_end))
    return Plan(method=strategy, vessels=plans, crane_identities=True)
