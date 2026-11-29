"""Independent post-run verification of a simulation result.

Every check is recomputed from the result (not from the engine's internal state). A run
whose checks fail must not be reported as a valid result.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import asdict, dataclass

from intelligence.domain.records import TerminalDataset
from intelligence.domain.rules import berth_fits_vessel
from intelligence.simulation.events import EventType
from intelligence.simulation.results import ResourceInterval, SimulationResult

EPS = 1e-9


@dataclass(frozen=True)
class Check:
    name: str
    passed: bool
    detail: str


def _overlaps(intervals: list[ResourceInterval]) -> list[str]:
    by_res: dict[str, list[ResourceInterval]] = defaultdict(list)
    for i in intervals:
        by_res[i.resource].append(i)
    clashes = []
    for res, items in by_res.items():
        items.sort(key=lambda i: (i.start_h, i.end_h))
        for a, b in zip(items, items[1:], strict=False):
            if b.start_h < a.end_h - EPS:
                clashes.append(
                    f"{res}: {a.visit_code}[{a.start_h:.3f},{a.end_h:.3f}) vs "
                    f"{b.visit_code}[{b.start_h:.3f},{b.end_h:.3f})"
                )
    return clashes


def verify(result: SimulationResult, ds: TerminalDataset) -> list[Check]:
    cfg = result.config
    checks: list[Check] = []

    def check(name: str, problems: list[str], ok_detail: str) -> None:
        checks.append(
            Check(name, not problems, ok_detail if not problems else "; ".join(problems[:5]))
        )

    # 1. event ordering
    times = [e.time_h for e in result.events]
    bad = [
        f"seq {i}" for i, (a, b) in enumerate(zip(times, times[1:], strict=False)) if b < a - EPS
    ]
    check("event_time_monotonic", bad, f"{len(times)} events in non-decreasing time order")

    # 2. vessel lifecycle order
    problems = []
    for v in result.visits:
        chain = [
            v.arrival_h,
            v.berth_start_h,
            v.berthed_h,
            v.handling_start_h,
            v.handling_end_h,
            v.departure_h,
        ]
        present = [t for t in chain if t is not None]
        if any(b < a - EPS for a, b in zip(present, present[1:], strict=False)):
            problems.append(v.visit_code)
        seen_none = False
        for t in chain:
            if t is None:
                seen_none = True
            elif seen_none:
                problems.append(f"{v.visit_code} (gap)")
                break
    check(
        "vessel_lifecycle_order",
        problems,
        "arrival <= berthing <= handling <= departure for all visits",
    )

    # 3-4. berth exclusivity and compatibility
    check(
        "berth_exclusive", _overlaps(result.berth_occupations), "no berth holds two vessels at once"
    )
    vessels = {v.code: v for v in ds.vessels}
    berths = {b.code: b for b in ds.berths}
    outcomes = {v.visit_code: v for v in result.visits}
    incompatible = []
    for occ in result.berth_occupations:
        vessel = vessels[outcomes[occ.visit_code].vessel_code]
        berth = berths[occ.resource]
        if not berth_fits_vessel(
            berth_length_m=berth.length_m,
            berth_depth_m=berth.depth_m,
            vessel_length_m=vessel.length_m,
            vessel_draft_m=vessel.draft_m,
            length_margin_m=cfg.length_margin_m,
            under_keel_clearance_m=cfg.under_keel_clearance_m,
        ):
            incompatible.append(f"{occ.visit_code}@{occ.resource}")
    check("berth_compatibility", incompatible, "every vessel berthed at a compatible berth")

    # 5. no new berthing during a closure
    during = [
        f"{o.visit_code}@{o.resource} t={o.start_h:.2f}"
        for o in result.berth_occupations
        for c in result.berth_closures
        if c.resource == o.resource and c.start_h - EPS <= o.start_h < c.end_h - EPS
    ]
    check(
        "berth_closure_respected",
        during,
        f"no berthing starts during a closure ({len(result.closure_overruns)} overrun(s) logged)",
    )

    # 6-8. cranes
    check(
        "crane_exclusive",
        _overlaps(result.crane_assignments),
        "no crane serves two vessels at once",
    )
    down_violations = [
        f"{a.resource}: {a.visit_code} during {d.kind}"
        for a in result.crane_assignments
        for d in result.crane_downtime
        if a.resource == d.resource and a.start_h < d.end_h - EPS and d.start_h < a.end_h - EPS
    ]
    check(
        "crane_downtime_respected", down_violations, "no crane works during maintenance or failure"
    )
    too_many = []
    by_visit: dict[str, list[ResourceInterval]] = defaultdict(list)
    for a in result.crane_assignments:
        by_visit[a.visit_code].append(a)
    for visit, items in by_visit.items():
        points = sorted([(i.start_h, 1) for i in items] + [(i.end_h, -1) for i in items])
        level = peak = 0
        for _, d in points:
            level += d
            peak = max(peak, level)
        if peak > cfg.max_cranes_per_vessel:
            too_many.append(f"{visit}: {peak}")
    check(
        "crane_limit_per_vessel",
        too_many,
        f"<= {cfg.max_cranes_per_vessel} simultaneous cranes per vessel",
    )

    # 9. moves conservation
    problems = []
    for v in result.visits:
        assigned = sum(a.moves or 0 for a in by_visit.get(v.visit_code, []))
        if assigned != v.moves_done:
            problems.append(f"{v.visit_code}: cranes {assigned} != handled {v.moves_done}")
        if v.departure_h is not None and v.moves_done != v.moves:
            problems.append(f"{v.visit_code}: departed with {v.moves_done}/{v.moves} moves")
        if v.moves_done > v.moves:
            problems.append(f"{v.visit_code}: handled more than required")
    check(
        "moves_conservation", problems, "crane moves = vessel moves; departed vessels fully handled"
    )

    transfers: dict[tuple[str, str], int] = defaultdict(int)
    for e in result.events:
        if e.event_type is EventType.YARD_TRANSFER and e.details:
            transfers[(e.visit_code, e.details["direction"])] += e.quantity or 0
    mismatch = [
        v.visit_code
        for v in result.visits
        if transfers[(v.visit_code, "DISCHARGE")] + transfers[(v.visit_code, "LOAD")]
        != v.moves_done
        or transfers[(v.visit_code, "DISCHARGE")] > v.import_moves
        or transfers[(v.visit_code, "LOAD")] > v.export_moves
    ]
    check(
        "transfer_events_consistent",
        mismatch,
        "YARD_TRANSFER events sum to handled moves per visit",
    )

    # 10-11. yard
    occ = [o for _, o in result.yard_series]
    problems = []
    if occ and min(occ) < 0:
        problems.append(f"negative occupancy {min(occ)}")
    if occ and max(occ) > result.yard_capacity and not cfg.allow_yard_overflow:
        problems.append(f"peak {max(occ)} > capacity {result.yard_capacity}")
    check("yard_capacity", problems, f"0 <= occupancy <= {result.yard_capacity} at all times")
    expected = (
        result.yard_initial + sum(result.yard_inflow.values()) - sum(result.yard_outflow.values())
    )
    check(
        "yard_conservation",
        [] if expected == result.yard_final else [f"final {result.yard_final} != {expected}"],
        "final = initial + inflows - outflows",
    )
    discharged = result.yard_inflow.get("DISCHARGE", 0)
    loaded = result.yard_outflow.get("LOAD", 0)
    handled = sum(v.moves_done for v in result.visits)
    check(
        "yard_vessel_flows",
        [] if discharged + loaded == handled else [f"{discharged}+{loaded} != {handled}"],
        "yard discharge + load flows = moves handled at the quay",
    )

    # 12. vessel conservation
    arrived = sum(1 for e in result.events if e.event_type is EventType.VESSEL_ARRIVAL)
    departed = sum(1 for e in result.events if e.event_type is EventType.VESSEL_DEPARTURE)
    in_system = sum(
        1 for v in result.visits if v.arrival_h <= result.end_h and v.departure_h is None
    )
    check(
        "vessel_conservation",
        [] if arrived == departed + in_system else [f"{arrived} != {departed} + {in_system}"],
        f"arrived ({arrived}) = departed ({departed}) + in system at end ({in_system})",
    )

    # 13. plan adherence (OPTIMIZED strategy only)
    if cfg.plan is not None:
        planned = {p.visit_code: p for p in cfg.plan}
        issues = [
            f"{o.visit_code} used {o.resource}, planned {planned[o.visit_code].berth_code}"
            for o in result.berth_occupations
            if o.visit_code in planned and planned[o.visit_code].berth_code != o.resource
        ]
        for berth in result.berth_codes:
            occupations = sorted(result.berth_occupations, key=lambda o: o.start_h)
            served = [o.visit_code for o in occupations if o.resource == berth]
            steps = sorted(cfg.plan, key=lambda p: p.berth_start_h)
            order = [p.visit_code for p in steps if p.berth_code == berth]
            if served != order[: len(served)]:
                issues.append(f"{berth} served {served[:5]}... instead of the planned order")
        check(
            "plan_followed",
            issues,
            "OPTIMIZED: every visit used its planned berth, in the planned order per berth",
        )
    return checks


def summary(checks: list[Check]) -> dict:
    return {
        "passed": all(c.passed for c in checks),
        "checks": [asdict(c) for c in checks],
    }
