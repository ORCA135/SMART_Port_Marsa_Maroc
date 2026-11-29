"""Optimisation tests: hand-solved instances, brute-force optimality, constraints, statuses."""

from __future__ import annotations

import itertools
import random
from dataclasses import replace
from datetime import UTC, datetime

import pytest

from intelligence.domain.enums import (
    MaintenanceType,
    ResourceType,
    SolverStatus,
    VesselClass,
    VisitStatus,
)
from intelligence.domain.records import (
    BerthRec,
    CraneRec,
    MaintenanceRec,
    TerminalDataset,
    VesselRec,
    VisitRec,
    YardZoneRec,
)
from intelligence.optimization.baselines import list_schedule
from intelligence.optimization.config import Method, ObjectiveWeights, PlanningConfig
from intelligence.optimization.plan import check_plan, evaluate_plan
from intelligence.optimization.problem import SCALE, build_problem, prechecks
from intelligence.optimization.runner import optimize
from intelligence.optimization.solvers.cpsat import map_status
from intelligence.synthetic.config import TerminalConfig, profile_config
from intelligence.synthetic.generator import generate_dataset

pytestmark = pytest.mark.unit

CFG = PlanningConfig(
    slot_minutes=30,
    efficiency_by_crane_count=[1.0],
    berthing_duration_h=0.5,
    unberthing_duration_h=0.5,
    deterministic=True,
    time_limit_s=5,
)


def terminal(vessels, *, berths=(("B1", 300, 13),), cranes=(("QC1", 10.0),), maintenance=()):
    """vessels: (code, length, priority, moves, eta_h)."""
    ds = TerminalDataset(start_time=datetime(2026, 1, 1, tzinfo=UTC), horizon_h=24)
    ds.berths = [
        BerthRec(c, c, length, depth, i * 400.0) for i, (c, length, depth) in enumerate(berths)
    ]
    ds.cranes = [CraneRec(c, c, prod) for c, prod in cranes]
    ds.yard_zones = [YardZoneRec("Y1", "Y", 10_000, 0)]
    ds.vessels = [
        VesselRec(c, c, VesselClass.OTHER, length, 30, 9, 1000, prio)
        for c, length, prio, _, _ in vessels
    ]
    ds.visits = [
        VisitRec(c, c, eta, moves, 0, VisitStatus.SCHEDULED) for c, _, _, moves, eta in vessels
    ]
    ds.maintenance = list(maintenance)
    return ds


# ------------------------------------------------------------------ problem & work rule
def test_problem_building_and_work_rule() -> None:
    ds = terminal([("A", 230, 3, 120, 0.25)], berths=(("B1", 300, 13), ("B2", 200, 10)),
                  cranes=(("QA", 20.0), ("QB", 10.0), ("QC", 10.0)))  # fmt: skip
    p = build_problem(ds, CFG.model_copy(update={"efficiency_by_crane_count": [1.0, 0.9, 0.8]}))
    v = p.vessels[0]
    assert v.berths == ("B1",)  # 230 + 10 > 200
    assert v.arrival_slot == 1  # 0.25 h rounded up to the next 30-min slot
    assert (v.q_min, v.q_max) == (1, 3)  # floor(230 / 70) = 3
    # QA alone: 20 mv/h x 0.5 h = 10 moves/slot -> 120 moves in 12 slots
    assert p.handling_slots(v, [p.cranes[0]]) == 12
    # QA+QB at 0.9: (9 + 4.5) moves/slot -> ceil(120 / 13.5) = 9 slots
    assert p.handling_slots(v, p.cranes[:2]) == 9
    assert (
        p.slots_for(SCALE * 3, 3) == 1 and p.slots_for(SCALE * 3, 4) == 2 and p.slots_for(7, 0) == 0
    )
    assert p.fastest_slots(v) <= p.nominal_slots(v) <= p.slowest_slots(v)


def test_downtime_windows_are_rounded_outwards() -> None:
    down = [MaintenanceRec(ResourceType.CRANE, "QC1", MaintenanceType.FAILURE, 1.2, 2.1)]
    p = build_problem(terminal([("A", 150, 3, 10, 0)], maintenance=down), CFG)
    assert p.cranes[0].downtime == ((2, 5),)  # [1.0 h, 2.5 h) in 30-min slots


# ------------------------------------------------------------------ hand-solved BAP
def _two_vessels():
    # A: 90 moves -> 9 h handling (+0.5 + 0.5) = 10 h; B: 10 moves -> 2 h occupation, priority 1
    return terminal([("A", 150, 3, 90, 0.0), ("B", 150, 1, 10, 1.0)])


def test_bap_hand_solved_instance() -> None:
    cfg = CFG.model_copy(update={"weights": ObjectiveWeights(alpha=1, beta=0, gamma=0, delta=0)})
    fifo = optimize(_two_vessels(), cfg, Method.FIFO)
    bap = optimize(_two_vessels(), cfg, Method.BAP)
    # FIFO: A 0 -> 10 h, B waits 9 h x weight 3 = 27
    assert fifo.status is SolverStatus.FEASIBLE and fifo.evaluation.objective == pytest.approx(27.0)
    # Optimal: keep the berth idle for 1 h, serve B 1 -> 3 h, then A waits 3 h x 1 = 3
    assert bap.status is SolverStatus.OPTIMAL
    rows = {r["visit_code"]: r for r in bap.plan_rows}
    assert rows["B"]["berth_start_h"] == 1.0 and rows["A"]["berth_start_h"] == 3.0
    assert bap.evaluation.objective == pytest.approx(3.0)
    assert bap.phases[0]["solver_objective_h"] == pytest.approx(3.0)  # solver agrees with evaluator
    assert bap.comparison["improvement_pct"] == pytest.approx(100 * 24 / 27, abs=1e-3)


def test_baseline_strategies_order() -> None:
    ds = terminal([("V1", 150, 3, 50, 0.0), ("V2", 150, 3, 50, 1.0), ("V3", 150, 1, 50, 2.0)])
    p = build_problem(ds, CFG)
    order = lambda plan: [v.visit_code for v in sorted(plan.vessels, key=lambda v: v.start_slot)]  # noqa: E731
    assert order(list_schedule(p, "FIFO")) == ["V1", "V2", "V3"]
    assert order(list_schedule(p, "PRIORITY")) == ["V1", "V3", "V2"]


# ------------------------------------------------------------------ brute force optimality
def _brute_force_bap(problem) -> float:
    w = problem.config.weights
    tau = problem.slot_h
    vessels = problem.vessels
    best = float("inf")
    occ = {v.code: problem.sigma + problem.nominal_slots(v) + problem.upsilon for v in vessels}
    for assignment in itertools.product(*[v.berths for v in vessels]):
        groups: dict[str, list] = {}
        for v, b in zip(vessels, assignment, strict=True):
            groups.setdefault(b, []).append(v)
        orders = [list(itertools.permutations(g)) for g in groups.values()]
        for combo in itertools.product(*orders):
            z = 0.0
            for seq in combo:
                t = 0
                for v in seq:  # left-shifted (semi-active) schedule
                    s = max(v.arrival_slot, t)
                    t = s + occ[v.code]
                    z += w.alpha * v.weight * (s * tau - v.arrival_h) + w.beta * (
                        t * tau - v.arrival_h
                    )
                    z += w.delta * max(0.0, t * tau - v.due_h)
            best = min(best, z)
    crane_h = sum(v.q_max * problem.nominal_slots(v) for v in vessels) * tau
    return best + w.gamma * crane_h


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_bap_matches_brute_force_on_random_instances(seed: int) -> None:
    rng = random.Random(seed)
    vessels = [(f"V{i}", rng.choice([150, 260]), rng.choice([1, 2, 3]), rng.randint(20, 120),
                round(rng.uniform(0, 6), 2)) for i in range(5)]  # fmt: skip
    # 2 berths (one only for small vessels); 10 cranes => crane capacity never binds
    ds = terminal(vessels, berths=(("BIG", 300, 13), ("SMALL", 200, 10)),
                  cranes=tuple((f"Q{i}", 10.0) for i in range(10)))  # fmt: skip
    cfg = CFG.model_copy(update={"weights": ObjectiveWeights(alpha=1, beta=0.2, gamma=0.05, delta=2),
                                 "due_allowance_h": 6.0, "time_limit_s": 30})  # fmt: skip
    outcome = optimize(ds, cfg, Method.BAP)
    assert outcome.status is SolverStatus.OPTIMAL
    problem = build_problem(ds, cfg).with_horizon(outcome.horizon_h)
    assert outcome.evaluation.objective == pytest.approx(_brute_force_bap(problem), abs=1e-6)


# ------------------------------------------------------------------ QCAP
def _crane_tradeoff(beta: float, gamma: float, method: Method):
    ds = terminal([("A", 250, 3, 120, 0.0)], cranes=(("QA", 10.0), ("QB", 10.0), ("QC", 10.0)))
    cfg = CFG.model_copy(update={"slot_minutes": 60, "efficiency_by_crane_count": [1.0, 0.9, 0.8],
                                 "berthing_duration_h": 1.0, "unberthing_duration_h": 1.0,
                                 "weights": ObjectiveWeights(alpha=1, beta=beta, gamma=gamma, delta=0)})  # fmt: skip
    return optimize(ds, cfg, method)


@pytest.mark.parametrize("method", [Method.BAP_QCAP, Method.INTEGRATED])
def test_qcap_crane_count_tradeoff(method: Method) -> None:
    # 1 crane: 12 h / 12 crane-h; 2 cranes: 7 h / 14 crane-h; 3 cranes: 5 h / 15 crane-h
    fast = _crane_tradeoff(beta=1.0, gamma=0.01, method=method)
    cheap = _crane_tradeoff(beta=0.01, gamma=10.0, method=method)
    assert fast.plan_rows[0]["n_cranes"] == 3 and fast.evaluation.terms_h["crane_hours"] == 15
    assert cheap.plan_rows[0]["n_cranes"] == 1 and cheap.evaluation.terms_h["crane_hours"] == 12
    assert fast.feasibility["passed"] and cheap.feasibility["passed"]
    if method is Method.INTEGRATED:
        assert fast.status is SolverStatus.OPTIMAL
    else:  # a decomposition never claims global optimality
        assert fast.status is SolverStatus.FEASIBLE and fast.phases[-1]["status"] == "OPTIMAL"


def test_qcap_avoids_crane_downtime() -> None:
    down = [
        MaintenanceRec(ResourceType.CRANE, "QA", MaintenanceType.PLANNED_MAINTENANCE, 0.0, 10.0)
    ]
    ds = terminal([("A", 150, 3, 100, 0.0)], cranes=(("QA", 20.0), ("QB", 10.0)), maintenance=down)
    out = optimize(ds, CFG, Method.INTEGRATED)
    assert out.status is SolverStatus.OPTIMAL
    assert out.plan_rows[0]["cranes"] == ["QB"]  # starting now with QB beats waiting 10 h for QA
    assert out.plan_rows[0]["handling_end_h"] == pytest.approx(10.5)  # 0.5 + 100 / 10
    assert out.feasibility["passed"]


# ------------------------------------------------------------------ infeasibility
def test_precheck_infeasibility_needs_no_solver() -> None:
    out = optimize(terminal([("HUGE", 400, 3, 10, 0)]), CFG, Method.INTEGRATED)
    assert out.status is SolverStatus.INFEASIBLE and not out.phases and out.plan is None
    assert out.diagnostics[0].code == "vessel_fits_no_berth"
    short = optimize(_two_vessels(), CFG.model_copy(update={"planning_horizon_h": 5.0}), Method.BAP)
    assert short.status is SolverStatus.INFEASIBLE
    assert {d.code for d in short.diagnostics} == {"horizon_too_short"}  # A needs 10 h


def test_solver_proves_infeasibility_and_explains_it() -> None:
    # Each vessel alone fits in 15 h, both together cannot share the single berth.
    ds = terminal([("A", 150, 3, 90, 0.0), ("B", 150, 3, 90, 0.0)])
    out = optimize(ds, CFG.model_copy(update={"planning_horizon_h": 15.0}), Method.INTEGRATED)
    assert out.status is SolverStatus.INFEASIBLE and out.plan is None and out.evaluation is None
    assert prechecks(build_problem(ds, CFG).with_horizon(15.0)) == []  # not a structural issue
    assert {d.code for d in out.diagnostics} == {"horizon"}


def test_infeasibility_core_names_the_closure() -> None:
    closure = [MaintenanceRec(ResourceType.BERTH, "B1", MaintenanceType.CLOSURE, 2.0, 20.0)]
    ds = terminal([("A", 150, 3, 40, 0.0)], maintenance=closure)  # needs 5 h on the only berth
    out = optimize(ds, CFG.model_copy(update={"planning_horizon_h": 15.0}), Method.BAP)
    assert out.status is SolverStatus.INFEASIBLE
    assert {d.code for d in out.diagnostics} >= {"closure"}


def test_soft_horizon_never_makes_the_model_infeasible() -> None:
    ds = terminal([("A", 150, 3, 90, 0.0), ("B", 150, 3, 90, 0.0)])
    cfg = CFG.model_copy(update={"planning_horizon_h": 15.0, "hard_horizon": False})
    assert optimize(ds, cfg, Method.INTEGRATED).status is SolverStatus.OPTIMAL


# ------------------------------------------------------------------ statuses
@pytest.mark.parametrize(
    ("cp", "limit", "expected"),
    [
        ("OPTIMAL", False, (SolverStatus.OPTIMAL, True)),
        ("FEASIBLE", False, (SolverStatus.FEASIBLE, True)),
        ("FEASIBLE", True, (SolverStatus.TIME_LIMIT, True)),
        ("UNKNOWN", True, (SolverStatus.TIME_LIMIT, False)),
        ("UNKNOWN", False, (SolverStatus.UNKNOWN, False)),
        ("INFEASIBLE", False, (SolverStatus.INFEASIBLE, False)),
        ("MODEL_INVALID", False, (SolverStatus.MODEL_INVALID, False)),
    ],
)
def test_status_mapping(cp: str, limit: bool, expected) -> None:
    assert map_status(cp, limit) == expected


def test_time_limit_is_reported_as_such() -> None:
    tc = profile_config("peak", seed=1)
    cfg = PlanningConfig.from_terminal_config(tc, time_limit_s=0.05, deterministic=True)
    out = optimize(generate_dataset(tc), cfg, Method.INTEGRATED)
    assert out.status is SolverStatus.TIME_LIMIT
    if out.has_solution:  # the best plan so far is returned only if it is genuinely feasible
        assert out.feasibility["passed"]
        assert out.phases[0]["gap"] is not None


# ------------------------------------------------------------------ checker
def test_checker_detects_injected_violations() -> None:
    ds = terminal([("A", 150, 3, 90, 0.0), ("B", 150, 1, 10, 1.0)], cranes=(("QC1", 10.0), ("QC2", 10.0)),
                  maintenance=[MaintenanceRec(ResourceType.CRANE, "QC2", MaintenanceType.FAILURE, 0, 30)])  # fmt: skip
    p = build_problem(ds, CFG).with_horizon(30)
    plan = list_schedule(p, "FIFO")
    assert check_plan(p, plan) == []
    a, b = plan.by_visit()["A"], plan.by_visit()["B"]
    broken = replace(plan, vessels=[
        replace(a, start_slot=a.start_slot, cranes=("QC2",)),          # crane during downtime
        replace(b, start_slot=a.start_slot + 1, handling_slots=1),     # berth overlap + too little work
    ])  # fmt: skip
    codes = {i.code for i in check_plan(p, broken)}
    assert {
        "crane_unavailable",
        "berth_overlap",
        "insufficient_work",
        "before_arrival",
    } >= codes - {"crane_overlap"}
    assert {"crane_unavailable", "berth_overlap", "insufficient_work"} <= codes
    early = replace(plan, vessels=[replace(b, start_slot=0), a])
    assert "before_arrival" in {i.code for i in check_plan(p, early)}
    too_many = replace(
        plan, vessels=[replace(a, n_cranes=5, cranes=("QC1", "QC2", "X", "Y", "Z")), b]
    )
    assert {"crane_count", "unknown_crane"} <= {i.code for i in check_plan(p, too_many)}
    late = replace(plan, vessels=[replace(a, start_slot=100), b])
    assert "horizon_exceeded" in {i.code for i in check_plan(p, late)}
    assert {"unplanned_vessel"} <= {i.code for i in check_plan(p, replace(plan, vessels=[a]))}


def test_evaluator_formulas() -> None:
    p = build_problem(_two_vessels(), CFG).with_horizon(30)
    plan = replace(list_schedule(p, "FIFO"))
    e = evaluate_plan(p, plan)
    # A: wait 0, turnaround 10 h; B: wait 9 h (weight 3), turnaround 11 h
    assert e.terms_h["weighted_waiting_h"] == pytest.approx(27.0)
    assert e.terms_h["turnaround_h"] == pytest.approx(21.0)
    assert e.terms_h["crane_hours"] == pytest.approx(10.0)  # 9 h + 1 h with one crane
    assert e.objective == pytest.approx(1 * 27 + 0.2 * 21 + 0.05 * 10 + 2 * 0)
    assert e.metrics["makespan_h"] == pytest.approx(12.0)  # B: 10 -> 12 h


# ------------------------------------------------------------------ generated datasets
@pytest.mark.parametrize("profile", ["normal", "peak", "disruption"])
def test_baselines_are_feasible_on_generated_datasets(profile: str) -> None:
    for seed in range(5):
        tc = profile_config(profile, seed=seed)
        ds = generate_dataset(tc)
        cfg = PlanningConfig.from_terminal_config(tc)
        for method in (Method.FIFO, Method.PRIORITY):
            out = optimize(ds, cfg, method)
            assert out.status is SolverStatus.FEASIBLE, out.feasibility
            assert out.feasibility["passed"]


def test_optimal_plan_is_never_worse_than_the_baselines() -> None:
    data = profile_config("disruption", seed=6).model_dump()
    data["demand"]["n_visits"] = 8
    tc = TerminalConfig.model_validate(data)
    ds = generate_dataset(tc)
    cfg = PlanningConfig.from_terminal_config(tc, deterministic=True, time_limit_s=60)
    out = optimize(ds, cfg, Method.INTEGRATED)
    assert out.status is SolverStatus.OPTIMAL
    fifo = optimize(ds, cfg, Method.FIFO).evaluation.objective
    prio = optimize(ds, cfg, Method.PRIORITY).evaluation.objective
    assert out.evaluation.objective <= min(fifo, prio) + 1e-6
    assert out.phases[0]["solver_objective_h"] == pytest.approx(out.evaluation.objective, abs=1e-3)


def test_deterministic_mode_is_reproducible() -> None:
    data = profile_config("normal", seed=2).model_dump()
    data["demand"]["n_visits"] = 10
    tc = TerminalConfig.model_validate(data)
    ds = generate_dataset(tc)
    cfg = PlanningConfig.from_terminal_config(tc, deterministic=True, time_limit_s=2)
    a, b = optimize(ds, cfg, Method.INTEGRATED), optimize(ds, cfg, Method.INTEGRATED)
    assert a.plan_rows == b.plan_rows and a.status == b.status
