"""Plans, the independent feasibility checker and the objective evaluator.

Every plan (heuristic or solver) is checked here against the problem with the same
work rule as the models. The objective is recomputed from the plan in hours and never
taken from the solver.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import asdict, dataclass, field
from typing import Any

from intelligence.optimization.problem import SCALE, Diagnostic, Problem


@dataclass(frozen=True)
class VesselPlan:
    visit_code: str
    berth_code: str
    start_slot: int  # berth start (mooring begins)
    handling_slots: int
    n_cranes: int
    cranes: tuple[str, ...] = ()  # empty when crane identities are not assigned (BAP)
    sigma: int = 0
    upsilon: int = 0

    @property
    def handling_start(self) -> int:
        return self.start_slot + self.sigma

    @property
    def handling_end(self) -> int:
        return self.handling_start + self.handling_slots

    @property
    def departure(self) -> int:
        return self.handling_end + self.upsilon


@dataclass
class Plan:
    method: str
    vessels: list[VesselPlan]
    crane_identities: bool

    def by_visit(self) -> dict[str, VesselPlan]:
        return {v.visit_code: v for v in self.vessels}

    def to_rows(self, problem: Problem) -> list[dict[str, Any]]:
        tau = problem.slot_h
        return [
            {
                "visit_code": v.visit_code,
                "berth_code": v.berth_code,
                "berth_start_h": v.start_slot * tau,
                "handling_start_h": v.handling_start * tau,
                "handling_end_h": v.handling_end * tau,
                "departure_h": v.departure * tau,
                "n_cranes": v.n_cranes,
                "cranes": list(v.cranes),
            }
            for v in sorted(self.vessels, key=lambda v: (v.start_slot, v.visit_code))
        ]


# ---------------------------------------------------------------------------- checker
def _overlaps(a: tuple[int, int], b: tuple[int, int]) -> bool:
    return a[0] < b[1] and b[0] < a[1] and a[0] < a[1] and b[0] < b[1]


def check_plan(problem: Problem, plan: Plan) -> list[Diagnostic]:
    issues: list[Diagnostic] = []
    vessels = {v.code: v for v in problem.vessels}
    berths = {b.code: b for b in problem.berths}
    cranes = {c.code: c for c in problem.cranes}

    seen = [v.visit_code for v in plan.vessels]
    for code in sorted(set(vessels) - set(seen)):
        issues.append(Diagnostic("unplanned_vessel", f"{code} has no plan", code))
    for code in sorted({c for c in seen if seen.count(c) > 1}):
        issues.append(Diagnostic("duplicate_plan", f"{code} is planned twice", code))

    per_berth: dict[str, list[tuple[int, int, str]]] = defaultdict(list)
    per_crane: dict[str, list[tuple[int, int, str]]] = defaultdict(list)
    for vp in plan.vessels:
        v = vessels.get(vp.visit_code)
        if v is None:
            issues.append(Diagnostic("unknown_vessel", f"{vp.visit_code} is not in the problem"))
            continue
        if vp.berth_code not in v.berths:
            issues.append(
                Diagnostic(
                    "incompatible_berth", f"{v.code} cannot use berth {vp.berth_code}", v.code
                )
            )
        if vp.start_slot < v.arrival_slot:
            issues.append(
                Diagnostic("before_arrival", f"{v.code} berths before its arrival", v.code)
            )
        if problem.config.hard_horizon and vp.departure > problem.horizon_slots:
            issues.append(
                Diagnostic(
                    "horizon_exceeded",
                    f"{v.code} departs at {vp.departure * problem.slot_h:.2f} h > horizon "
                    f"{problem.horizon_h:.2f} h",
                    v.code,
                )
            )
        if not v.q_min <= vp.n_cranes <= v.q_max:
            issues.append(
                Diagnostic(
                    "crane_count",
                    f"{v.code}: {vp.n_cranes} cranes outside [{v.q_min}, {v.q_max}]",
                    v.code,
                )
            )
        if vp.sigma != problem.sigma or vp.upsilon != problem.upsilon or vp.handling_slots < 0:
            issues.append(
                Diagnostic(
                    "bad_durations", f"{v.code}: inconsistent mooring/handling slots", v.code
                )
            )
        per_berth[vp.berth_code].append((vp.start_slot, vp.departure, v.code))

        if plan.crane_identities:
            if len(vp.cranes) != vp.n_cranes or len(set(vp.cranes)) != len(vp.cranes):
                issues.append(
                    Diagnostic(
                        "crane_list", f"{v.code}: crane list inconsistent with count", v.code
                    )
                )
            unknown = [c for c in vp.cranes if c not in cranes]
            if unknown:
                issues.append(
                    Diagnostic("unknown_crane", f"{v.code}: unknown cranes {unknown}", v.code)
                )
                continue
            capacity = sum(problem.rate(cranes[c], len(vp.cranes)) for c in vp.cranes)
            if v.moves and capacity * vp.handling_slots < SCALE * v.moves:
                issues.append(
                    Diagnostic(
                        "insufficient_work",
                        f"{v.code}: cranes cannot handle {v.moves} moves in time",
                        v.code,
                    )
                )
            for c in vp.cranes:
                per_crane[c].append((vp.handling_start, vp.handling_end, v.code))
        elif (
            v.moves
            and vp.n_cranes * problem.nominal_rate(vp.n_cranes) * vp.handling_slots
            < SCALE * v.moves
        ):
            issues.append(
                Diagnostic("insufficient_work", f"{v.code}: nominal capacity insufficient", v.code)
            )

    for code, items in per_berth.items():
        items.sort()
        for (s1, e1, a), (s2, e2, b) in zip(items, items[1:], strict=False):
            if _overlaps((s1, e1), (s2, e2)):
                issues.append(
                    Diagnostic("berth_overlap", f"berth {code}: {a} and {b} overlap", code)
                )
        for window in berths[code].closures if code in berths else ():
            for s, e, a in items:
                if _overlaps((s, e), window):
                    issues.append(
                        Diagnostic("berth_closed", f"{a} occupies berth {code} during a closure", a)
                    )

    if plan.crane_identities:
        for code, items in per_crane.items():
            items.sort()
            for (s1, e1, a), (s2, e2, b) in zip(items, items[1:], strict=False):
                if _overlaps((s1, e1), (s2, e2)):
                    issues.append(
                        Diagnostic("crane_overlap", f"crane {code}: {a} and {b} overlap", code)
                    )
            for window in cranes[code].downtime:
                for s, e, a in items:
                    if _overlaps((s, e), window):
                        issues.append(
                            Diagnostic(
                                "crane_unavailable", f"crane {code} works on {a} during downtime", a
                            )
                        )
    else:
        # aggregate crane capacity (cumulative): working + down cranes <= |K| at every slot
        deltas: dict[int, int] = defaultdict(int)
        for vp in plan.vessels:
            if vp.handling_slots > 0:
                deltas[vp.handling_start] += vp.n_cranes
                deltas[vp.handling_end] -= vp.n_cranes
        for c in problem.cranes:
            for s, e in c.downtime:
                deltas[s] += 1
                deltas[e] -= 1
        level = 0
        for t in sorted(deltas):
            level += deltas[t]
            if level > len(problem.cranes):
                issues.append(
                    Diagnostic(
                        "crane_capacity",
                        f"{level} cranes needed at slot {t} > {len(problem.cranes)}",
                    )
                )
                break
    return issues


# ---------------------------------------------------------------------------- evaluator
@dataclass
class Evaluation:
    terms_h: dict[str, float]  # raw terms (hours)
    weighted: dict[str, float]  # weight x term
    objective: float  # Z (hours)
    metrics: dict[str, float]
    per_vessel: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def evaluate_plan(problem: Problem, plan: Plan) -> Evaluation:
    tau = problem.slot_h
    w = problem.config.weights
    vessels = {v.code: v for v in problem.vessels}
    rows = []
    for vp in plan.vessels:
        v = vessels[vp.visit_code]
        wait = vp.start_slot * tau - v.arrival_h
        turnaround = vp.departure * tau - v.arrival_h
        lateness = max(0.0, vp.departure * tau - v.due_h)
        crane_h = vp.n_cranes * vp.handling_slots * tau
        rows.append(
            {
                "visit_code": v.code,
                "priority": v.priority,
                "weight": v.weight,
                "waiting_h": round(wait, 6),
                "turnaround_h": round(turnaround, 6),
                "service_h": round(vp.handling_slots * tau, 6),
                "crane_hours": round(crane_h, 6),
                "lateness_h": round(lateness, 6),
                "weighted_waiting_h": round(v.weight * wait, 6),
            }
        )
    terms = {
        "weighted_waiting_h": sum(r["weighted_waiting_h"] for r in rows),
        "turnaround_h": sum(r["turnaround_h"] for r in rows),
        "crane_hours": sum(r["crane_hours"] for r in rows),
        "lateness_h": sum(r["lateness_h"] for r in rows),
    }
    weighted = {
        "alpha_x_weighted_waiting": w.alpha * terms["weighted_waiting_h"],
        "beta_x_turnaround": w.beta * terms["turnaround_h"],
        "gamma_x_crane_hours": w.gamma * terms["crane_hours"],
        "delta_x_lateness": w.delta * terms["lateness_h"],
    }
    n = len(rows) or 1
    metrics = {
        "vessels": len(rows),
        "avg_waiting_h": sum(r["waiting_h"] for r in rows) / n,
        "max_waiting_h": max((r["waiting_h"] for r in rows), default=0.0),
        "avg_turnaround_h": terms["turnaround_h"] / n,
        "late_vessels": sum(1 for r in rows if r["lateness_h"] > 0),
        "makespan_h": max((vp.departure for vp in plan.vessels), default=0) * tau,
        "avg_cranes_per_vessel": sum(vp.n_cranes for vp in plan.vessels) / n,
    }
    return Evaluation(
        terms_h={k: round(v, 6) for k, v in terms.items()},
        weighted={k: round(v, 6) for k, v in weighted.items()},
        objective=round(sum(weighted.values()), 6),
        metrics={k: round(v, 6) for k, v in metrics.items()},
        per_vessel=sorted(rows, key=lambda r: r["visit_code"]),
    )
