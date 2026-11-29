"""Quay Crane Assignment Problem (CP-SAT). See docs/mathematical_models/bap.md §5.

``solve_qcap`` keeps the given berth per vessel (start times stay free);
``solve_integrated`` decides berths and cranes together.
"""

from __future__ import annotations

from intelligence.optimization.plan import Plan
from intelligence.optimization.problem import Problem
from intelligence.optimization.solvers.cpsat import INTEGRATED, QCAP, SolveResult, solve


def solve_qcap(problem: Problem, berths: dict[str, str], hint: Plan | None = None) -> SolveResult:
    return solve(problem, QCAP, fixed_berths=berths, hint=hint)


def solve_integrated(problem: Problem, hint: Plan | None = None) -> SolveResult:
    return solve(problem, INTEGRATED, hint=hint)
