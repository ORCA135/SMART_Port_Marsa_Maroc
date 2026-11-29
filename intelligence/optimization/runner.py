"""End-to-end planning: problem -> baselines -> horizon -> pre-checks -> solve -> verify.

Status semantics for the *run* (see docs/mathematical_models/bap.md §7):
* heuristics: FEASIBLE when the plan passes every check, UNKNOWN otherwise (never OPTIMAL);
* BAP / INTEGRATED: the CP-SAT status of that model;
* BAP_QCAP: a decomposition gives a feasible plan for the integrated problem, never a proof
  of global optimality. An OPTIMAL QCAP phase therefore yields FEASIBLE for the run, and
  each phase keeps its own status in ``phases``.
A solver plan that fails the independent checker raises ``PlanVerificationError``.
"""

from __future__ import annotations

import time
from dataclasses import asdict, dataclass, field
from typing import Any

from ortools import __version__ as ortools_version

from intelligence.domain.enums import SolverStatus
from intelligence.domain.records import TerminalDataset
from intelligence.optimization import ALGORITHM_VERSION
from intelligence.optimization.bap import solve_bap
from intelligence.optimization.baselines import list_schedule
from intelligence.optimization.config import Method, PlanningConfig
from intelligence.optimization.plan import Evaluation, Plan, check_plan, evaluate_plan
from intelligence.optimization.problem import Diagnostic, Problem, build_problem, prechecks
from intelligence.optimization.qcap import solve_integrated, solve_qcap


class PlanVerificationError(RuntimeError):
    """A solver returned a plan that violates the problem constraints (a bug, never hidden)."""


@dataclass
class OptimizationOutcome:
    method: Method
    status: SolverStatus
    has_solution: bool
    solver: str
    horizon_h: float
    plan: Plan | None
    plan_rows: list[dict[str, Any]]
    evaluation: Evaluation | None
    feasibility: dict[str, Any]
    phases: list[dict[str, Any]]
    diagnostics: list[Diagnostic]
    baseline_fifo: dict[str, Any]
    comparison: dict[str, Any] | None
    runtime_s: float
    notes: list[str] = field(default_factory=list)
    problem_summary: dict[str, Any] = field(default_factory=dict)

    def result_dict(self) -> dict[str, Any]:
        return {
            "method": self.method.value,
            "status": self.status.value,
            "has_solution": self.has_solution,
            "solver": self.solver,
            "algorithm_version": ALGORITHM_VERSION,
            "horizon_h": self.horizon_h,
            "plan": self.plan_rows,
            "crane_identities": bool(self.plan and self.plan.crane_identities),
            "evaluation": self.evaluation.to_dict() if self.evaluation else None,
            "feasibility": self.feasibility,
            "phases": self.phases,
            "diagnostics": [asdict(d) for d in self.diagnostics],
            "baseline_fifo": self.baseline_fifo,
            "comparison": self.comparison,
            "runtime_s": round(self.runtime_s, 4),
            "notes": self.notes,
            "problem": self.problem_summary,
        }


def _summary(problem: Problem) -> dict[str, Any]:
    return {
        "vessels": len(problem.vessels),
        "berths": [b.code for b in problem.berths],
        "cranes": [c.code for c in problem.cranes],
        "slot_minutes": problem.config.slot_minutes,
        "horizon_slots": problem.horizon_slots,
        "total_moves": sum(v.moves for v in problem.vessels),
        "closure_windows": sum(len(b.closures) for b in problem.berths),
        "downtime_windows": sum(len(c.downtime) for c in problem.cranes),
    }


def _feasibility(problem: Problem, plan: Plan) -> dict[str, Any]:
    issues = check_plan(problem, plan)
    return {
        "passed": not issues,
        "issues": [asdict(i) for i in issues[:50]],
        "issue_count": len(issues),
    }


def optimize(ds: TerminalDataset, cfg: PlanningConfig, method: Method) -> OptimizationOutcome:
    started = time.perf_counter()
    solver_name = f"OR-Tools CP-SAT {ortools_version}"
    if method in (Method.FIFO, Method.PRIORITY):
        solver_name = f"heuristic dispatch {method.value}"

    base = build_problem(ds, cfg)
    structural = prechecks(base)

    def stop(
        status: SolverStatus, diagnostics: list[Diagnostic], problem: Problem, **extra
    ) -> OptimizationOutcome:
        return OptimizationOutcome(
            method=method,
            status=status,
            has_solution=False,
            solver=solver_name,
            horizon_h=problem.horizon_h,
            plan=None,
            plan_rows=[],
            evaluation=None,
            feasibility={"passed": False, "issues": [], "issue_count": 0},
            phases=extra.get("phases", []),
            diagnostics=diagnostics,
            baseline_fifo=extra.get("baseline", {}),
            comparison=None,
            runtime_s=time.perf_counter() - started,
            notes=extra.get("notes", []),
            problem_summary=_summary(problem),
        )

    if structural:
        return stop(
            SolverStatus.INFEASIBLE, structural, base, notes=["pre-check failed: no solver run"]
        )

    # FIFO baseline: reference for comparison, default horizon and solver warm start.
    fifo = list_schedule(base, "FIFO")
    fifo_end = max((vp.departure for vp in fifo.vessels), default=0) * base.slot_h
    horizon_h = cfg.planning_horizon_h or max(ds.horizon_h, fifo_end + 24.0)
    problem = base.with_horizon(horizon_h)
    fifo_eval = evaluate_plan(problem, fifo)
    baseline = {
        "objective": fifo_eval.objective,
        "terms_h": fifo_eval.terms_h,
        "metrics": fifo_eval.metrics,
        "feasibility": _feasibility(problem, fifo),
    }

    horizon_issues = prechecks(problem)
    if horizon_issues:
        return stop(
            SolverStatus.INFEASIBLE,
            horizon_issues,
            problem,
            baseline=baseline,
            notes=["pre-check failed: no solver run"],
        )

    phases: list[dict[str, Any]] = []
    notes: list[str] = []
    diagnostics: list[Diagnostic] = []
    plan: Plan | None
    if method in (Method.FIFO, Method.PRIORITY):
        plan = fifo if method is Method.FIFO else list_schedule(problem, "PRIORITY")
        feas = _feasibility(problem, plan)
        status = SolverStatus.FEASIBLE if feas["passed"] else SolverStatus.UNKNOWN
        if not feas["passed"]:
            notes.append(
                "heuristic plan violates hard constraints (see feasibility); not a solution"
            )
        notes.append("heuristic: optimality is not claimed")
        has_solution = True
    else:
        if method is Method.BAP:
            final = solve_bap(problem, hint=fifo)
            phases.append(final.summary())
            notes.append(
                "BAP uses nominal crane capacity (identical cranes at mean productivity); "
                "crane identities are assigned by BAP_QCAP / INTEGRATED"
            )
            status = final.status
        elif method is Method.INTEGRATED:
            final = solve_integrated(problem, hint=fifo)
            phases.append(final.summary())
            status = final.status
        else:  # BAP_QCAP
            first = solve_bap(problem, hint=fifo)
            phases.append(first.summary())
            final = first
            if first.has_solution and first.plan is not None:
                berths = {vp.visit_code: vp.berth_code for vp in first.plan.vessels}
                final = solve_qcap(problem, berths, hint=fifo)
                phases.append(final.summary())
            status = final.status
            if status is SolverStatus.OPTIMAL:
                status = SolverStatus.FEASIBLE
                notes.append(
                    "decomposition BAP -> QCAP: the QCAP phase is optimal for the BAP berth "
                    "assignment; global optimality is not proven"
                )
            if status is SolverStatus.INFEASIBLE and final is not first:
                notes.append(
                    "QCAP infeasible for the berths chosen by the BAP (decomposition limit)"
                )
        diagnostics = list(final.diagnostics)
        plan = final.plan
        has_solution = final.has_solution and plan is not None
        if has_solution:
            feas = _feasibility(problem, plan)  # type: ignore[arg-type]
            if not feas["passed"]:
                raise PlanVerificationError(
                    f"{method.value}: solver plan violates constraints: {feas['issues'][:3]}"
                )
        else:
            feas = {"passed": False, "issues": [], "issue_count": 0}

    evaluation = evaluate_plan(problem, plan) if has_solution and plan is not None else None
    comparison = None
    if evaluation is not None and baseline["feasibility"]["passed"] and fifo_eval.objective > 0:
        comparison = {
            "fifo_objective": fifo_eval.objective,
            "objective": evaluation.objective,
            "improvement_pct": round(
                100 * (fifo_eval.objective - evaluation.objective) / fifo_eval.objective, 4
            ),
            "comparable": bool(plan and plan.crane_identities),
            "note": "positive = better than FIFO; BAP plans use nominal crane capacity and are not "
            "directly comparable"
            if plan and not plan.crane_identities
            else "positive = better than FIFO",
        }
    return OptimizationOutcome(
        method=method,
        status=status,
        has_solution=has_solution,
        solver=solver_name,
        horizon_h=problem.horizon_h,
        plan=plan if has_solution else None,
        plan_rows=plan.to_rows(problem) if has_solution and plan else [],
        evaluation=evaluation,
        feasibility=feas,
        phases=phases,
        diagnostics=diagnostics,
        baseline_fifo=baseline,
        comparison=comparison,
        runtime_s=time.perf_counter() - started,
        notes=notes,
        problem_summary=_summary(problem),
    )
