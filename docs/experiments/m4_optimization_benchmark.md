# Experiment M4-1: heuristics vs CP-SAT berth and crane planning

**Date:** 2026-11-28 · **Algorithm:** bap-qcap-cpsat/1.0.0 · **Solver:** OR-Tools CP-SAT 9.15
(8 workers, wall-clock limit **20 s per solver phase**) · **Machine:** developer laptop (Windows)
· **Script:** `python scripts/experiments/m4_optimization_benchmark.py 20 3`

## Design

* Profiles normal, peak and disruption; dataset seeds 0–2; default synthetic terminal
  (3 berths, 6 cranes); 15-min slots; default weights α=1, β=0.2, γ=0.05, δ=2.
* Two instance sizes: **10 visits** and the **profile default** (30, or 42 for peak).
* Methods: FIFO and PRIORITY (non-delay dispatching heuristics), BAP→QCAP (decomposition)
  and INTEGRATED (single CP-SAT model).
* Improvement = (Z_FIFO − Z) / Z_FIFO, with Z recomputed from each plan by the independent
  evaluator. **All 72 plans passed the independent feasibility checker.**

Parallel CP-SAT with wall-clock limits is not bit-reproducible. Statuses and gaps are reported
as observed; deterministic mode (`deterministic=true`) is used in the automated tests.

## Results: mean over 3 seeds

### 10 visits

| Profile | Method | Improvement vs FIFO (mean, min–max) | Statuses | Mean time |
|---------|--------|------------------------------------:|----------|----------:|
| normal | PRIORITY | 0.00% | 3× FEASIBLE | 0.0 s |
| normal | BAP_QCAP | 13.46% (0.00–40.39) | 3× FEASIBLE | 0.2 s |
| normal | INTEGRATED | 13.46% (0.00–40.39) | **3× OPTIMAL** | 0.1 s |
| peak | PRIORITY | 0.00% | 3× FEASIBLE | 0.0 s |
| peak | BAP_QCAP | 20.46% (9.21–33.41) | 3× FEASIBLE | 0.8 s |
| peak | INTEGRATED | 21.84% (13.35–33.41) | **3× OPTIMAL** | 1.0 s |
| disruption | PRIORITY | 0.00% | 3× FEASIBLE | 0.0 s |
| disruption | BAP_QCAP | 13.45% (0.00–39.98) | 3× FEASIBLE | 0.2 s |
| disruption | INTEGRATED | 13.45% (0.00–39.98) | **3× OPTIMAL** | 0.1 s |

### 30 visits (42 for peak)

| Profile | Method | Improvement vs FIFO (mean, min–max) | Statuses | Mean final gap | Mean time |
|---------|--------|------------------------------------:|----------|---------------:|----------:|
| normal | PRIORITY | 0.00% | 3× FEASIBLE | – | 0.0 s |
| normal | BAP_QCAP | 4.41% (2.00–7.11) | 3× FEASIBLE (both phases OPTIMAL) | 0 | 6.9 s |
| normal | INTEGRATED | 4.41% (2.00–7.11) | **3× OPTIMAL** | 0 | 8.0 s |
| peak | PRIORITY | 2.26% (0.00–4.56) | 3× FEASIBLE | – | 0.0 s |
| peak | BAP_QCAP | 39.02% (11.06–72.33) | 3× TIME_LIMIT | 0.263 | 33.5 s |
| peak | INTEGRATED | 39.28% (15.49–69.67) | 3× TIME_LIMIT | 0.370 | 20.2 s |
| disruption | PRIORITY | 1.84% (0.00–5.51) | 3× FEASIBLE | – | 0.0 s |
| disruption | BAP_QCAP | 16.18% (4.58–29.31) | 3× FEASIBLE (both phases OPTIMAL) | 0 | 17.6 s |
| disruption | INTEGRATED | 16.13% (4.55–29.31) | 3× TIME_LIMIT | 0.133 | 20.1 s |

## Observations

1. **Small instances are solved to proven optimality** (all nine 10-visit INTEGRATED runs,
   about 1 s or less). On these instances the decomposition BAP→QCAP reached the proven
   optimum in 8/9 cases. The exception is peak seed 1 (105.23 vs optimum 100.43, 4.8%
   worse), a concrete cost of fixing berths before choosing cranes. This is why a
   decomposition is labelled FEASIBLE, never OPTIMAL.
2. **Normal 30-visit instances are solved to optimality** in 5–13 s. The optimised plans
   improve the objective by 2–7% over FIFO. With berths only about 21% busy, there is
   little room for improvement.
3. **Congested instances are where optimisation pays off.** Peak demand improves by 11–72%
   (mean about 39%), disruption by 5–29%. For example, peak seed 0: FIFO Z = 1228.6
   (mean wait 6.5 h); BAP→QCAP Z = 340.0 (mean wait 2.0 h).
4. **Optimality is not proven on peak instances within 20 s.** Gaps of 12–46% remain,
   meaning the true optimum could be up to that much lower than the plan returned. They are
   reported as TIME_LIMIT with the gap, never as OPTIMAL. On peak seed 0 the decomposition
   found a better plan (340.0) than the integrated model in its 20 s (372.6), even though the
   integrated model's optimum is at least as good. This is a time-limit effect.
5. **PRIORITY dispatching rarely beats FIFO** on this objective (0–5.5%). Priority weights
   favour priority-1 vessels, but non-delay dispatching only reorders vessels that are
   already waiting.
6. Gaps are relative to Z in hours. The earlier, misleadingly small gaps computed on CP-SAT's
   internal objective were corrected before this experiment (see `bap.md` §8b).

These numbers describe the synthetic model and its assumptions only; they are not estimates
for the Port of Casablanca. Robustness of the plans under uncertainty (simulating them with
stochastic arrivals and failures) is part of Milestone 8.
