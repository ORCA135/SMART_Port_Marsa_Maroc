"""OPTIMIZED strategy: a stored optimisation plan executed inside the stochastic simulation."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from intelligence.optimization.config import Method, PlanningConfig
from intelligence.optimization.runner import optimize
from intelligence.simulation.config import (
    ArrivalMode,
    PlanStep,
    SimulationConfig,
    Strategy,
    plan_from_rows,
)
from intelligence.simulation.engine import SimulationInputError, simulate
from intelligence.simulation.verification import verify
from intelligence.synthetic.config import profile_config
from intelligence.synthetic.generator import generate_dataset


@pytest.fixture(scope="module")
def planned():
    tc = profile_config("normal", seed=11)
    ds = generate_dataset(tc)
    pcfg = PlanningConfig.from_terminal_config(tc, time_limit_s=5, deterministic=True)
    outcome = optimize(ds, pcfg, Method.INTEGRATED)
    assert outcome.has_solution
    return tc, ds, outcome


def _cfg(tc, rows, **kw) -> SimulationConfig:
    return SimulationConfig.from_terminal_config(
        tc, strategy=Strategy.OPTIMIZED, plan=plan_from_rows(rows), **kw
    )


def test_plan_is_followed_and_every_check_passes(planned) -> None:
    tc, ds, outcome = planned
    result = simulate(ds, _cfg(tc, outcome.plan_rows, seed=3, failure_mtbf_h=60.0))
    checks = {c.name: c for c in verify(result, ds)}
    assert all(c.passed for c in checks.values()), [c for c in checks.values() if not c.passed]
    assert checks["plan_followed"].passed
    planned_berth = {r["visit_code"]: r["berth_code"] for r in outcome.plan_rows}
    assert {o.visit_code: o.resource for o in result.berth_occupations} == planned_berth


def test_deterministic_execution_reproduces_the_plan_order_and_cranes(planned) -> None:
    tc, ds, outcome = planned
    cfg = _cfg(tc, outcome.plan_rows, arrival_mode=ArrivalMode.SCHEDULED, productivity_noise_cv=0.0,
               use_dataset_downtime=True)  # fmt: skip
    result = simulate(ds, cfg)
    rows = {r["visit_code"]: r for r in outcome.plan_rows}
    # never more cranes at the same time than planned (fewer only while cranes are down)
    for visit, row in rows.items():
        spans = [(a.start_h, a.end_h) for a in result.crane_assignments if a.visit_code == visit]
        peak = max(sum(1 for s, e in spans if s <= t < e) for t, _ in spans)
        assert peak <= row["n_cranes"], (visit, peak, row["n_cranes"])
    for berth in {r["berth_code"] for r in outcome.plan_rows}:
        served = [o.visit_code for o in sorted(result.berth_occupations, key=lambda o: o.start_h)
                  if o.resource == berth]  # fmt: skip
        order = [r["visit_code"] for r in sorted(outcome.plan_rows, key=lambda r: r["berth_start_h"])
                 if r["berth_code"] == berth]  # fmt: skip
        assert served == order


def test_same_seed_gives_identical_runs(planned) -> None:
    tc, ds, outcome = planned
    cfg = _cfg(tc, outcome.plan_rows, seed=5)
    a, b = simulate(ds, cfg), simulate(ds, cfg)
    assert [(o.resource, o.visit_code, o.start_h) for o in a.berth_occupations] == [
        (o.resource, o.visit_code, o.start_h) for o in b.berth_occupations
    ]


def test_plan_required_only_for_optimized(planned) -> None:
    tc, _, outcome = planned
    with pytest.raises(ValidationError, match="plan is required"):
        SimulationConfig.from_terminal_config(tc, strategy=Strategy.OPTIMIZED)
    with pytest.raises(ValidationError, match="plan is required"):
        SimulationConfig.from_terminal_config(tc, plan=plan_from_rows(outcome.plan_rows))
    step = PlanStep(visit_code="V", berth_code="B1", berth_start_h=0, n_cranes=1)
    with pytest.raises(ValidationError, match="only once"):
        SimulationConfig.from_terminal_config(tc, strategy=Strategy.OPTIMIZED, plan=[step, step])


def test_plan_must_match_the_dataset(planned) -> None:
    tc, ds, outcome = planned
    with pytest.raises(SimulationInputError, match="does not match"):
        simulate(ds, _cfg(tc, outcome.plan_rows[:-1]))
    bad = [dict(r) for r in outcome.plan_rows]
    bad[0]["berth_code"] = "NOPE"
    with pytest.raises(SimulationInputError, match="not AVAILABLE"):
        simulate(ds, _cfg(tc, bad))


def test_plan_fit_before_a_closure_is_executed_with_the_planned_crane() -> None:
    """Regression (found by experiment M8-1): the plan fits V1 on B1 before a closure using
    the fast crane QC1. The simulation must not re-judge the fit with the *mean* crane
    productivity (which would overlap the closure and delay V1 by the whole closure)."""
    from intelligence.domain.enums import MaintenanceType, ResourceType
    from intelligence.domain.records import MaintenanceRec
    from tests.unit.test_simulation import BASE, outcome, terminal

    closure = [MaintenanceRec(ResourceType.BERTH, "B1", MaintenanceType.CLOSURE, 13, 30)]
    ds = terminal(
        [("V1", 150, 3, 200, 0, 0.0)],
        cranes=[("QC1", 20.0), ("QC2", 5.0)],  # mean 12.5 moves/h
        maintenance=closure,
    )
    # planned: moor 0, handle 200 moves at 20/h from 1 to 11, depart 11.5 (< closure at 13)
    step = PlanStep(visit_code="VIS-V1", berth_code="B1", berth_start_h=0.0, n_cranes=1,
                    cranes=["QC1"], occupation_h=11.5)  # fmt: skip
    cfg = SimulationConfig.model_validate(
        {**BASE.model_dump(), "strategy": Strategy.OPTIMIZED, "plan": [step.model_dump()]}
    )
    r = simulate(ds, cfg)
    v = outcome(r, "V1")
    assert (v.berth_start_h, v.handling_end_h, v.departure_h) == (0, 11, 11.5)
    assert {a.resource for a in r.crane_assignments} == {"QC1"}
    assert all(c.passed for c in verify(r, ds))
    # without the planned occupation, V1 waited for the end of the closure (berthed at 30 h)
