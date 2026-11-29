"""CP-SAT model for BAP, QCAP and integrated BAP+QCAP (docs/mathematical_models/bap.md).

One builder, three modes:
* ``BAP``        berths + start times; nominal crane count, aggregate crane capacity (4).
* ``QCAP``       berths fixed (given), start times free; crane identities, counts, durations.
* ``INTEGRATED`` berths, start times and cranes together.

Relaxable constraint groups (vessel horizon, berth closures, crane downtime) carry one
literal each. In normal solves the literal is forced to true. In diagnostic solves it
becomes an *assumption*, so CP-SAT can return an infeasible subset of them.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ortools.sat.python import cp_model

from intelligence.domain.enums import SolverStatus
from intelligence.optimization.plan import Plan, VesselPlan
from intelligence.optimization.problem import SCALE, Diagnostic, Problem

OBJ_SCALE = 10_000  # objective coefficients: round(OBJ_SCALE * weight * tau)
LATENESS_RES = 100  # lateness measured in 1/100 slot
LIMIT_FRACTION = 0.98  # run time >= 98% of the limit counts as "limit reached"

BAP, QCAP, INTEGRATED = "BAP", "QCAP", "INTEGRATED"


@dataclass
class SolveResult:
    mode: str
    status: SolverStatus
    has_solution: bool
    plan: Plan | None
    cp_status: str
    solver_objective_h: float | None = None  # solver objective converted back to hours
    best_bound_h: float | None = None
    gap: float | None = None
    wall_time_s: float = 0.0
    deterministic_time: float = 0.0
    stats: dict[str, Any] = field(default_factory=dict)
    diagnostics: list[Diagnostic] = field(default_factory=list)

    def summary(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "status": self.status.value,
            "has_solution": self.has_solution,
            "cp_sat_status": self.cp_status,
            "solver_objective_h": self.solver_objective_h,
            "best_bound_h": self.best_bound_h,
            "gap": self.gap,
            "wall_time_s": round(self.wall_time_s, 4),
            "deterministic_time": round(self.deterministic_time, 4),
            **self.stats,
        }


def map_status(cp_status: str, limit_reached: bool) -> tuple[SolverStatus, bool]:
    """Translate a CP-SAT status into the platform status (and whether a plan exists)."""
    if cp_status == "OPTIMAL":
        return SolverStatus.OPTIMAL, True
    if cp_status == "FEASIBLE":
        return (SolverStatus.TIME_LIMIT if limit_reached else SolverStatus.FEASIBLE), True
    if cp_status == "INFEASIBLE":
        return SolverStatus.INFEASIBLE, False
    if cp_status == "MODEL_INVALID":
        return SolverStatus.MODEL_INVALID, False
    return (SolverStatus.TIME_LIMIT if limit_reached else SolverStatus.UNKNOWN), False


class _Builder:
    def __init__(
        self,
        problem: Problem,
        mode: str,
        fixed_berths: dict[str, str] | None,
        diagnostic: bool,
    ) -> None:
        self.p = problem
        self.mode = mode
        self.fixed = fixed_berths or {}
        self.diagnostic = diagnostic
        self.m = cp_model.CpModel()
        self.assumptions: list[tuple[cp_model.IntVar, str]] = []
        self.vars: dict[str, Any] = {"s": {}, "p": {}, "x": {}, "u": {}, "y": {}, "z": {}}
        cfg = problem.config
        tau = problem.slot_h
        w = cfg.weights
        self.c_wait = {v.code: round(OBJ_SCALE * w.alpha * v.weight * tau) for v in problem.vessels}
        self.c_turn = round(OBJ_SCALE * w.beta * tau)
        self.c_crane = round(OBJ_SCALE * w.gamma * tau)
        self.c_late = round(OBJ_SCALE * w.delta * tau / LATENESS_RES)

    def _relaxable(self, name: str) -> cp_model.IntVar:
        lit = self.m.new_bool_var(name)
        if self.diagnostic:
            self.assumptions.append((lit, name))
        else:
            self.m.add(lit == 1)
        return lit

    def build(self) -> None:
        p, m = self.p, self.m
        sigma, upsilon = p.sigma, p.upsilon
        horizon = p.horizon_slots
        bounds = {v.code: (p.fastest_slots(v), p.slowest_slots(v)) for v in p.vessels}
        ub = max([horizon, *(v.arrival_slot for v in p.vessels)]) + sum(
            sigma + hi + upsilon for _, hi in bounds.values()
        )
        berth_intervals: dict[str, list] = {b.code: [] for b in p.berths}
        crane_intervals: dict[str, list] = {c.code: [] for c in p.cranes}
        handling_intervals, handling_demands = [], []
        objective = []

        for v in p.vessels:
            s = m.new_int_var(v.arrival_slot, ub, f"s[{v.code}]")
            if self.mode == BAP:
                dur: Any = p.nominal_slots(v)
                p_hi = dur
            else:
                p_lo, p_hi = bounds[v.code]
                dur = m.new_int_var(p_lo, p_hi, f"p[{v.code}]")
            self.vars["s"][v.code], self.vars["p"][v.code] = s, dur
            # CP-SAT intervals need affine bounds: explicit handling start/end and departure
            hs = m.new_int_var(v.arrival_slot + sigma, ub, f"hs[{v.code}]")
            he = m.new_int_var(v.arrival_slot + sigma, ub, f"he[{v.code}]")
            dep = m.new_int_var(v.arrival_slot, ub, f"dep[{v.code}]")
            m.add(hs == s + sigma)
            m.add(he == hs + dur)
            m.add(dep == he + upsilon)

            options = [self.fixed[v.code]] if v.code in self.fixed else list(v.berths)
            xs = []
            for b in options:
                x = m.new_bool_var(f"x[{v.code},{b}]")
                berth_intervals[b].append(
                    m.new_optional_interval_var(
                        s, sigma + dur + upsilon, dep, x, f"berth[{v.code},{b}]"
                    )
                )
                self.vars["x"][(v.code, b)] = x
                xs.append(x)
            m.add_exactly_one(xs)

            if p.config.hard_horizon:
                m.add(dep <= horizon).only_enforce_if(self._relaxable(f"horizon:{v.code}"))

            if self.mode == BAP:
                handling_intervals.append(m.new_interval_var(hs, dur, he, f"h[{v.code}]"))
                handling_demands.append(v.q_max)
            else:
                ys = {}
                for q in v.crane_counts:
                    ys[q] = m.new_bool_var(f"y[{v.code},{q}]")
                    self.vars["y"][(v.code, q)] = ys[q]
                m.add_exactly_one(ys.values())
                us, zs = {}, {}
                for c in p.cranes:
                    u = m.new_bool_var(f"u[{v.code},{c.code}]")
                    z = m.new_int_var(0, p_hi, f"z[{v.code},{c.code}]")
                    # exact linearisation of z = dur * u
                    m.add(z <= dur)
                    m.add(z <= p_hi * u)
                    m.add(z >= dur - p_hi * (1 - u))
                    crane_intervals[c.code].append(
                        m.new_optional_interval_var(hs, dur, he, u, f"crane[{v.code},{c.code}]")
                    )
                    us[c.code], zs[c.code] = u, z
                    self.vars["u"][(v.code, c.code)] = u
                    self.vars["z"][(v.code, c.code)] = z
                m.add(sum(us.values()) == sum(q * y for q, y in ys.items()))
                ranked = sorted(p.cranes, key=lambda c: -c.productivity)
                for q, y in ys.items():
                    m.add(
                        sum(p.rate(c, q) * zs[c.code] for c in p.cranes) >= SCALE * v.moves
                    ).only_enforce_if(y)
                    # valid strengthening (tighter LP relaxation, same feasible set):
                    # crane-slots = q x duration, and duration >= fastest possible with q cranes
                    m.add(sum(zs.values()) == q * dur).only_enforce_if(y)
                    m.add(dur >= p.handling_slots(v, ranked[:q])).only_enforce_if(y)
                objective.append(self.c_crane * sum(zs.values()))

            late = m.new_int_var(0, LATENESS_RES * ub, f"late[{v.code}]")
            m.add(late >= LATENESS_RES * dep - round(LATENESS_RES * v.due_h / p.slot_h))
            objective.append(self.c_wait[v.code] * s + self.c_turn * dep + self.c_late * late)

        for b in p.berths:
            for k, (s0, e0) in enumerate(b.closures):
                lit = self._relaxable(f"closure:{b.code}#{k}:{s0}-{e0}")
                berth_intervals[b.code].append(
                    m.new_optional_fixed_size_interval_var(
                        s0, e0 - s0, lit, f"closure[{b.code},{k}]"
                    )
                )
            m.add_no_overlap(berth_intervals[b.code])

        downtime_intervals, downtime_demands = [], []
        for c in p.cranes:
            for k, (s0, e0) in enumerate(c.downtime):
                lit = self._relaxable(f"downtime:{c.code}#{k}:{s0}-{e0}")
                iv = m.new_optional_fixed_size_interval_var(s0, e0 - s0, lit, f"down[{c.code},{k}]")
                crane_intervals[c.code].append(iv)
                downtime_intervals.append(iv)
                downtime_demands.append(1)
        if self.mode == BAP:
            m.add_cumulative(
                handling_intervals + downtime_intervals,
                handling_demands + downtime_demands,
                len(p.cranes),
            )
        else:
            for c in p.cranes:
                m.add_no_overlap(crane_intervals[c.code])
        m.minimize(sum(objective))

    def add_hint(self, plan: Plan) -> None:
        for vp in plan.vessels:
            if vp.visit_code not in self.vars["s"]:
                continue
            self.m.add_hint(self.vars["s"][vp.visit_code], vp.start_slot)
            for (code, b), x in self.vars["x"].items():
                if code == vp.visit_code:
                    self.m.add_hint(x, int(b == vp.berth_code))
            if self.mode == BAP or not plan.crane_identities:
                continue
            self.m.add_hint(self.vars["p"][vp.visit_code], vp.handling_slots)
            for (code, q), y in self.vars["y"].items():
                if code == vp.visit_code:
                    self.m.add_hint(y, int(q == vp.n_cranes))
            for (code, c), u in self.vars["u"].items():
                if code == vp.visit_code:
                    on = c in vp.cranes
                    self.m.add_hint(u, int(on))
                    self.m.add_hint(self.vars["z"][(code, c)], vp.handling_slots if on else 0)

    def objective_constant_h(self) -> float:
        """Terms dropped from the solver objective (−arrival offsets; BAP crane-hours)."""
        w = self.p.config.weights
        const = -sum(
            w.alpha * v.weight * v.arrival_h + w.beta * v.arrival_h for v in self.p.vessels
        )
        if self.mode == BAP:
            const += (
                w.gamma
                * self.p.slot_h
                * sum(v.q_max * self.p.nominal_slots(v) for v in self.p.vessels)
            )
        return const

    def extract(self, solver: cp_model.CpSolver) -> Plan:
        p = self.p
        out = []
        for v in p.vessels:
            berth = next(
                b for (code, b), x in self.vars["x"].items() if code == v.code and solver.value(x)
            )
            dur = self.vars["p"][v.code]
            dur_val = dur if isinstance(dur, int) else solver.value(dur)
            if self.mode == BAP:
                n, cranes = v.q_max, ()
            else:
                cranes = tuple(
                    sorted(
                        c
                        for (code, c), u in self.vars["u"].items()
                        if code == v.code and solver.value(u)
                    )
                )
                n = len(cranes)
            out.append(
                VesselPlan(
                    v.code,
                    berth,
                    solver.value(self.vars["s"][v.code]),
                    dur_val,
                    n,
                    cranes,
                    p.sigma,
                    p.upsilon,
                )
            )
        method = {BAP: "CP_SAT_BAP", QCAP: "CP_SAT_QCAP", INTEGRATED: "CP_SAT_INTEGRATED"}[
            self.mode
        ]
        return Plan(method=method, vessels=out, crane_identities=self.mode != BAP)


def _configure(
    solver: cp_model.CpSolver, problem: Problem, time_limit: float, single: bool
) -> None:
    cfg = problem.config
    solver.parameters.random_seed = cfg.random_seed
    if cfg.deterministic or single:
        solver.parameters.num_workers = 1
        solver.parameters.max_deterministic_time = time_limit
    else:
        solver.parameters.num_workers = cfg.num_workers
        solver.parameters.max_time_in_seconds = time_limit


def solve(
    problem: Problem,
    mode: str,
    *,
    fixed_berths: dict[str, str] | None = None,
    hint: Plan | None = None,
    time_limit_s: float | None = None,
) -> SolveResult:
    if mode not in (BAP, QCAP, INTEGRATED):
        raise ValueError(f"unknown mode {mode}")
    if mode == QCAP and not fixed_berths:
        raise ValueError("QCAP needs fixed berth assignments")
    limit = time_limit_s or problem.config.time_limit_s
    builder = _Builder(problem, mode, fixed_berths, diagnostic=False)
    builder.build()
    if hint is not None and problem.config.use_baseline_hint:
        builder.add_hint(hint)
    solver = cp_model.CpSolver()
    _configure(solver, problem, limit, single=False)
    cp_status = solver.status_name(solver.solve(builder.m))
    used = solver.deterministic_time if problem.config.deterministic else solver.wall_time
    status, has_solution = map_status(cp_status, used >= LIMIT_FRACTION * limit)

    result = SolveResult(
        mode=mode,
        status=status,
        has_solution=has_solution,
        plan=None,
        cp_status=cp_status,
        wall_time_s=solver.wall_time,
        deterministic_time=solver.deterministic_time,
        stats={
            "variables": len(builder.m.proto.variables),
            "constraints": len(builder.m.proto.constraints),
            "conflicts": solver.num_conflicts,
            "branches": solver.num_branches,
            "time_limit_s": limit,
            "deterministic": problem.config.deterministic,
        },
    )
    if has_solution:
        result.plan = builder.extract(solver)
        const = builder.objective_constant_h()
        result.solver_objective_h = round(solver.objective_value / OBJ_SCALE + const, 6)
        result.best_bound_h = round(solver.best_objective_bound / OBJ_SCALE + const, 6)
        # relative gap on Z in hours (the solver's internal objective omits constants)
        z, zb = result.solver_objective_h, result.best_bound_h
        result.gap = round(max(0.0, z - zb) / max(1e-9, abs(z)), 6)
    elif status is SolverStatus.INFEASIBLE:
        result.diagnostics = diagnose(problem, mode, fixed_berths, min(limit, 30.0))
    return result


def diagnose(
    problem: Problem, mode: str, fixed_berths: dict[str, str] | None, time_limit: float
) -> list[Diagnostic]:
    """Infeasible subset of relaxable constraints, via CP-SAT assumptions."""
    builder = _Builder(problem, mode, fixed_berths, diagnostic=True)
    builder.build()
    if not builder.assumptions:
        return [
            Diagnostic(
                "core_constraints",
                "the model is infeasible even without relaxable constraints "
                "(berth compatibility / work requirements)",
            )
        ]
    builder.m.add_assumptions([lit for lit, _ in builder.assumptions])
    solver = cp_model.CpSolver()
    _configure(solver, problem, time_limit, single=True)
    status = solver.status_name(solver.solve(builder.m))
    if status != "INFEASIBLE":
        return [Diagnostic("diagnosis_inconclusive", f"diagnostic solve ended with {status}")]
    index_to_name = {lit.index: name for lit, name in builder.assumptions}
    core = [
        index_to_name[i]
        for i in solver.sufficient_assumptions_for_infeasibility()
        if i in index_to_name
    ]
    tau = problem.slot_h
    out = []
    for name in core:
        kind, _, rest = name.partition(":")
        if kind == "horizon":
            out.append(
                Diagnostic(
                    "horizon",
                    f"{rest} cannot depart within the planning horizon "
                    f"({problem.horizon_h:.2f} h) together with the other constraints",
                    rest,
                )
            )
        else:
            resource, _, window = rest.partition("#")
            s0, _, e0 = window.partition(":")[2].partition("-")
            label = "berth closure" if kind == "closure" else "crane downtime"
            out.append(
                Diagnostic(
                    kind,
                    f"{label} of {resource} [{int(s0) * tau:.2f} h, {int(e0) * tau:.2f} h)",
                    resource,
                )
            )
    if not out:
        out.append(
            Diagnostic("core_empty", "CP-SAT reported infeasibility without an assumption core")
        )
    return out
