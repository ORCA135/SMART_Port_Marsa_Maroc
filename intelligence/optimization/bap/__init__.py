"""Berth Allocation Problem (CP-SAT, nominal crane capacity).

See docs/mathematical_models/bap.md §4.
"""

from __future__ import annotations

from intelligence.optimization.plan import Plan
from intelligence.optimization.problem import Problem
from intelligence.optimization.solvers.cpsat import BAP, SolveResult, solve


def solve_bap(problem: Problem, hint: Plan | None = None) -> SolveResult:
    return solve(problem, BAP, hint=hint)
