# Experiment M8-1: FIFO vs PRIORITY vs OPTIMIZED inside the simulation

**Data: synthetic only.** The datasets are produced by the platform's generator (profiles
`normal`, `peak`, `disruption`). The results compare strategies *inside this model*. They are
not forecasts for the Port of Casablanca or any real terminal.

## Question

Milestone 4 showed that CP-SAT plans beat FIFO and PRIORITY dispatching **in the planning
model**. Does that advantage survive when the plan is executed in the discrete-event
simulation, which models things the planner does not: dynamic crane reallocation, crane
failures, productivity noise, yard flows and arrival deviations?

## Method

* **Strategies**:
  * FIFO and PRIORITY are the simulation's own dispatchers.
  * OPTIMIZED executes the CP-SAT INTEGRATED plan (berths, order per berth, crane count and
    crane identities). Execution rule: sequence-preserving, earliest start. See
    [simulation_model.md](../mathematical_models/simulation_model.md#optimized-strategy).
* **Plans**: INTEGRATED with weights α = 1, β = 0.2, γ = 0.05, δ = 2 (defaults), 15-min slots,
  planned on ETAs, 8 workers and a 30 s wall-clock limit per phase. FIFO and PRIORITY plans
  are evaluated with the same plan evaluator. Plans with parallel workers are not
  bit-reproducible, so every plan is stored in the results file.
* **Datasets**: 3 profiles × dataset seeds 0, 1, 2. Normal and disruption have 30 visits,
  peak has 42.
* **Settings**:
  * *as planned*: ETA arrivals, no productivity noise, no extra failures (the dataset's
    planned maintenance still applies); one run. It checks plan fidelity.
  * *disturbed*: ETA + N(0, 3 h) arrival noise, 10% lognormal productivity noise, extra crane
    failures (MTBF 150 h, MTTR 4 h); 10 replications with seeds 1000–1009 shared by all
    strategies (common random numbers).
* **Statistics**: paired differences (strategy − FIFO) per seed, mean with a Student-t 95%
  interval. "*" marks intervals that exclude 0. Every simulation passed all verification
  checks, including `plan_followed`.
* **Reproduce**:
  `python scripts/experiments/m8_strategy_comparison.py 10 3 30`, then
  `python scripts/experiments/m8_summarize.py`.
  The raw results are in `results/m8_strategy_comparison.json`. The run took 203 s on
  Windows 11, Python 3.14.5, CPU "Intel64 Family 6 Model 170".

## Bug found and fixed during the experiment

The first run showed an OPTIMAL plan losing badly to FIFO even *as planned*
(disruption seed 0: weighted waiting 2.18 h vs 0.83 h). A per-visit trace found a single
visit that waited 80 h:

* The plan fitted that visit on berth B2 just before a planned closure, using a specific fast crane.
* The executor re-checked the fit with the **mean** crane productivity, found an overlap with
  the closure, and held the vessel until the closure ended.
* The executor also did not use the planned crane.

Fix:

* A planned visit's closure check now uses the plan's own occupation window. The planner
  verified it against the known closures; real overruns still delay the closure, as for
  every strategy.
* Planned cranes are taken first when they are idle.

A regression test (`test_plan_fit_before_a_closure_is_executed_with_the_planned_crane`)
reproduces the mechanism, and fails without the fix. All numbers below come from the
corrected executor.

## Results

#### Plans (deterministic evaluator, objective Z in hours; lower is better)

| Profile | Dataset | Visits | CP-SAT status | Gap | Solve (s) | Z FIFO | Z PRIORITY | Z CP-SAT | CP-SAT vs FIFO |
|---|---|---|---|---|---|---|---|---|---|
| normal | 0 | 30 | OPTIMAL | 0% | 14.8 | 189.7 | 189.7 | 181.9 | −4.1% |
| normal | 1 | 30 | OPTIMAL | 0% | 13.5 | 143.7 | 143.7 | 140.9 | −2.0% |
| normal | 2 | 30 | OPTIMAL | 0% | 4.8 | 226.1 | 226.1 | 210.0 | −7.1% |
| peak | 0 | 42 | TIME_LIMIT | 28% | 30.1 | 1228.6 | 1172.6 | 341.7 | −72.2% |
| peak | 1 | 42 | TIME_LIMIT | 32% | 30.1 | 481.5 | 481.5 | 342.3 | −28.9% |
| peak | 2 | 42 | TIME_LIMIT | 46% | 30.1 | 875.7 | 856.1 | 747.2 | −14.7% |
| disruption | 0 | 30 | OPTIMAL | 0% | 15.1 | 388.8 | 388.8 | 274.8 | −29.3% |
| disruption | 1 | 30 | TIME_LIMIT | 2% | 30.1 | 180.1 | 180.1 | 171.9 | −4.6% |
| disruption | 2 | 30 | OPTIMAL | 0% | 29.9 | 614.9 | 581.0 | 524.7 | −14.7% |

#### Simulation, as planned: priority-weighted waiting (h)

| Profile | Dataset | FIFO | PRIORITY | OPTIMIZED |
|---|---|---|---|---|
| normal | 0 | 0.53 | 0.53 | 0.52 |
| normal | 1 | 0.02 | 0.02 | 0.02 |
| normal | 2 | 1.04 | 1.04 | 0.85 |
| peak | 0 | 2.30 | 1.51 | 1.44 |
| peak | 1 | 1.15 | 1.15 | 1.35 |
| peak | 2 | 4.00 | 3.39 | 4.30 |
| disruption | 0 | 0.83 | 0.83 | 0.66 |
| disruption | 1 | 0.07 | 0.07 | 0.07 |
| disruption | 2 | 4.45 | 3.89 | 3.70 |

#### Simulation, disturbed: priority-weighted waiting (h)

Mean over the replications; Δ = strategy − FIFO, paired by seed, 95% t-interval; * = interval excludes 0.

| Profile | Dataset | FIFO | PRIORITY | OPTIMIZED | Δ PRIORITY | Δ OPTIMIZED |
|---|---|---|---|---|---|---|
| normal | 0 | 0.67 | 0.67 | 0.63 | +0.00 [+0.00, +0.00] | -0.04 [-0.10, +0.03] |
| normal | 1 | 0.05 | 0.05 | 0.15 | +0.00 [+0.00, +0.00] | +0.10 [+0.02, +0.19] * |
| normal | 2 | 1.60 | 1.53 | 1.35 | -0.07 [-0.32, +0.19] | -0.24 [-0.60, +0.12] |
| peak | 0 | 2.52 | 2.06 | 2.30 | -0.47 [-0.81, -0.12] * | -0.23 [-0.98, +0.52] |
| peak | 1 | 1.28 | 1.32 | 1.62 | +0.04 [-0.01, +0.09] | +0.34 [-0.17, +0.85] |
| peak | 2 | 4.65 | 4.11 | 4.78 | -0.53 [-0.72, -0.34] * | +0.13 [-0.37, +0.64] |
| disruption | 0 | 1.00 | 1.00 | 1.22 | +0.00 [+0.00, +0.00] | +0.22 [-0.24, +0.69] |
| disruption | 1 | 0.18 | 0.21 | 0.49 | +0.03 [-0.04, +0.11] | +0.31 [+0.14, +0.49] * |
| disruption | 2 | 4.84 | 4.49 | 4.20 | -0.35 [-0.85, +0.15] | -0.64 [-0.76, -0.52] * |

#### Simulation, as planned: average turnaround (h)

| Profile | Dataset | FIFO | PRIORITY | OPTIMIZED |
|---|---|---|---|---|
| normal | 0 | 16.00 | 16.00 | 15.99 |
| normal | 1 | 14.31 | 14.31 | 14.54 |
| normal | 2 | 17.10 | 17.10 | 17.29 |
| peak | 0 | 16.46 | 16.50 | 16.34 |
| peak | 1 | 17.32 | 17.32 | 18.52 |
| peak | 2 | 20.96 | 21.09 | 22.29 |
| disruption | 0 | 19.94 | 19.94 | 20.94 |
| disruption | 1 | 16.97 | 16.97 | 17.96 |
| disruption | 2 | 23.62 | 23.47 | 23.98 |

#### Simulation, disturbed: average turnaround (h)

Mean over the replications; Δ = strategy − FIFO, paired by seed, 95% t-interval; * = interval excludes 0.

| Profile | Dataset | FIFO | PRIORITY | OPTIMIZED | Δ PRIORITY | Δ OPTIMIZED |
|---|---|---|---|---|---|---|
| normal | 0 | 16.56 | 16.56 | 16.68 | +0.00 [+0.00, +0.00] | +0.12 [+0.06, +0.19] * |
| normal | 1 | 14.67 | 14.67 | 15.03 | +0.00 [+0.00, +0.00] | +0.36 [+0.27, +0.45] * |
| normal | 2 | 17.90 | 17.87 | 18.19 | -0.03 [-0.23, +0.17] | +0.29 [-0.24, +0.81] |
| peak | 0 | 16.84 | 16.84 | 17.49 | +0.00 [-0.08, +0.09] | +0.66 [+0.23, +1.09] * |
| peak | 1 | 18.06 | 18.12 | 19.12 | +0.06 [-0.04, +0.17] | +1.06 [+0.65, +1.48] * |
| peak | 2 | 21.67 | 21.69 | 23.23 | +0.03 [-0.06, +0.11] | +1.56 [+1.10, +2.02] * |
| disruption | 0 | 20.38 | 20.39 | 22.26 | +0.01 [-0.00, +0.03] | +1.88 [+1.15, +2.61] * |
| disruption | 1 | 17.55 | 17.57 | 18.77 | +0.01 [-0.01, +0.03] | +1.21 [+1.00, +1.43] * |
| disruption | 2 | 24.24 | 24.52 | 24.85 | +0.28 [-0.33, +0.89] | +0.61 [+0.42, +0.80] * |

#### Simulation, as planned: crane utilisation (%)

| Profile | Dataset | FIFO | PRIORITY | OPTIMIZED |
|---|---|---|---|---|
| normal | 0 | 22.05 | 22.05 | 22.01 |
| normal | 1 | 24.18 | 24.18 | 24.18 |
| normal | 2 | 23.54 | 23.54 | 23.66 |
| peak | 0 | 31.28 | 31.28 | 31.33 |
| peak | 1 | 33.64 | 33.64 | 33.41 |
| peak | 2 | 34.60 | 34.60 | 34.57 |
| disruption | 0 | 27.78 | 27.78 | 27.80 |
| disruption | 1 | 30.26 | 30.26 | 30.24 |
| disruption | 2 | 28.88 | 28.82 | 29.07 |

#### Simulation, disturbed: crane utilisation (%)

Mean over the replications; Δ = strategy − FIFO, paired by seed, 95% t-interval; * = interval excludes 0.

| Profile | Dataset | FIFO | PRIORITY | OPTIMIZED | Δ PRIORITY | Δ OPTIMIZED |
|---|---|---|---|---|---|---|
| normal | 0 | 23.34 | 23.34 | 23.35 | +0.00 [+0.00, +0.00] | +0.01 [-0.03, +0.04] |
| normal | 1 | 25.24 | 25.24 | 25.27 | +0.00 [+0.00, +0.00] | +0.03 [-0.03, +0.08] |
| normal | 2 | 24.58 | 24.57 | 24.91 | -0.01 [-0.03, +0.01] | +0.33 [+0.04, +0.62] * |
| peak | 0 | 32.74 | 32.73 | 32.89 | -0.00 [-0.02, +0.01] | +0.15 [-0.04, +0.34] |
| peak | 1 | 35.10 | 35.08 | 34.81 | -0.02 [-0.07, +0.04] | -0.29 [-0.43, -0.15] * |
| peak | 2 | 36.03 | 36.02 | 35.99 | -0.01 [-0.03, +0.01] | -0.04 [-0.19, +0.11] |
| disruption | 0 | 29.14 | 29.14 | 29.17 | +0.01 [-0.00, +0.02] | +0.04 [-0.06, +0.13] |
| disruption | 1 | 31.80 | 31.80 | 31.66 | -0.00 [-0.03, +0.02] | -0.14 [-0.27, -0.01] * |
| disruption | 2 | 30.15 | 30.13 | 30.40 | -0.02 [-0.05, +0.00] | +0.25 [+0.17, +0.32] * |

#### Tally of paired differences (disturbed, weighted waiting)

- PRIORITY-FIFO: lower waiting on 2, higher on 0, no significant difference on 7 of 9 datasets
- OPTIMIZED-FIFO: lower waiting on 1, higher on 2, no significant difference on 6 of 9 datasets

## Interpretation

1. **Plan fidelity is good.** *As planned*, executed visits start on or before their planned
   start: in a separate per-visit trace of peak seed 2 (plan re-solved), only 3 of 42 visits differ by more than 1 h,
   all earlier. The executed waiting is close to, or better than, what the planning model
   predicts.
2. **Large plan-level gains shrink inside the simulation.** CP-SAT beats the *plan-level*
   FIFO baseline by 2–72% in Z. That baseline keeps a fixed crane count during each handling.
   The simulation's FIFO dispatcher re-allocates cranes as soon as they become idle, so it is
   a much stronger reference. For example, on peak seed 0 the plan-level FIFO has
   Z = 1228.6 h, but the simulated FIFO waits only 2.30 h (weighted).
3. **Under disturbances OPTIMIZED is not uniformly better.**
   * Weighted waiting is significantly lower on 1 of 9 datasets (disruption seed 2, −0.64 h),
     significantly higher on 2 (normal seed 1, disruption seed 1, up to +0.31 h) and not
     significantly different on 6.
   * PRIORITY is significantly better than FIFO on 2 peak datasets and never significantly worse.
4. **Turnaround is the price of the plan.** Turnaround is longer with OPTIMIZED on 8 of 9
   datasets (+0.1 to +1.9 h, significant). Two causes: the planner trades crane-hours against
   waiting (γ > 0), and a fixed crane count cannot absorb failures the way dynamic allocation
   can.
5. **What this means for the design.** A static, offline plan is fragile when the conditions
   it assumed change. The evidence points to:
   * *rolling-horizon re-planning* (re-optimising with actual arrivals and crane states,
     `arrival_basis = ata`);
   * *dynamic crane allocation on top of the planned berth sequence*.

   Both are future work, not results.

## Limitations

* Synthetic terminal and demand. The weights α–δ are assumptions, not calibrated costs.
* Peak plans stopped at the 30 s time limit (gaps 28–46%). Better peak plans might change
  the peak rows.
* 3 datasets per profile and 10 replications. With few replications the intervals are wide.
  "Not significant" does not mean "equal".
* Crane identities are preferred, not forced, during execution. Crane travel and
  non-crossing constraints are modelled neither by the planner nor by the simulation.
