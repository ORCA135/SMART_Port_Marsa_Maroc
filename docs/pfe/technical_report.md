# Smart Port Digital Twin & Intelligent Congestion Management Platform

**Technical report — final-year engineering project (PFE)**

> **Data disclaimer.** Every dataset, run and result in this project is **synthetic**. The
> terminal is only *inspired by* the operational context of the Port of Casablanca. It does not
> use, reproduce or represent Marsa Maroc data, capacities or performance. Parameters are
> documented assumptions ([assumptions_and_scope.md](../requirements/assumptions_and_scope.md)).

## 1. Context and objectives

Container terminals lose time and money when vessels wait for a berth, cranes sit idle or
are overloaded, and the yard saturates. The project builds a platform that brings together:

1. a **synthetic but consistent terminal**: berths, quay cranes, yard zones, vessels, calls,
   maintenance;
2. a **discrete-event simulation** (SimPy) that reproduces congestion dynamics, and a KPI engine;
3. **mathematical optimisation** (OR-Tools CP-SAT) of berth allocation and quay crane assignment;
4. **machine learning** that predicts waiting time and congestion risk at a vessel's arrival;
5. a **digital twin** that replays any simulated run state by state;
6. a **web application** for operations, planning, what-if analysis, analytics and
   configuration.

Success criteria fixed at the start: nothing fabricated (every displayed number comes from a
stored, verified computation), reproducibility (seeds, stored configurations, versions),
explicit infeasibility and solver statuses, leakage-free ML evaluation, and synthetic data
labelled everywhere.

## 2. Architecture

A **modular monolith**: one FastAPI application, with domain engines in separate packages.

```
frontend/ (React 19, TypeScript, Vite, Tailwind, TanStack Query, Zustand, Recharts, SVG)
   │  HTTP /api/v1 (same origin: Vercel rewrites, or the Vite proxy locally)
backend/app/ (FastAPI, Pydantic, SQLAlchemy 2, Alembic)
   ├── api/routes ── services ── models (PostgreSQL)
   └── uses
intelligence/  synthetic · simulation · optimization · prediction · digital_twin · domain
analytics/     kpi_engine · timeseries · strategy_comparison
```

* **Datasets are the unit of isolation.** Every terminal record belongs to a dataset.
  Composite foreign keys forbid cross-dataset references, and baselines are locked. Every
  run (simulation, optimisation, prediction) points to its dataset and stores its full
  configuration, seed and engine version. See [data_model.md](../architecture/data_model.md).
* **Engines know nothing about the web layer.** They take plain records and return plain
  results. The services translate them, persist them, and map domain errors to HTTP 404,
  409 or 422.
* **Jobs run synchronously** by default (a simulation takes milliseconds; planning and
  training are bounded). A Celery/Redis queue is not implemented: `TASK_MODE=celery` is
  reserved and only adds a Redis health check.
* 85 API operations ([api.md](../architecture/api.md)), 8 UI pages
  ([frontend.md](../architecture/frontend.md)). Architecture decisions and deviations from
  the original brief are listed in [overview.md](../architecture/overview.md).

## 3. Synthetic data

A seeded generator (NumPy `SeedSequence` streams, one per concern) produces three profiles:
*normal*, *peak* (more and larger calls) and *disruption* (failures, closures). Each dataset
includes:

* the terminal (berths with lengths and depths, cranes with productivities, yard zones);
* vessels and visits (ETA, ATA, import and export moves);
* maintenance and a consistent operations log (FIFO dispatch, yard flows).

A validator checks:

* uniqueness and references;
* physical fit (length + margin, draft + under-keel clearance);
* time ordering and resource overlaps;
* yard capacity.

Invalid data is refused, and the report is stored. Yard parameters were calibrated in
[m2_yard_calibration.md](../experiments/m2_yard_calibration.md). Details:
[synthetic_data_generator.md](../requirements/synthetic_data_generator.md).

## 4. Discrete-event simulation and KPIs

The SimPy model ([simulation_model.md](../mathematical_models/simulation_model.md)) runs one
process per visit:

* arrival (ATA, ETA or ETA + noise), then queueing for a compatible berth;
* berthing, then crane allocation, with dynamic reallocation when cranes free up and
  interruption by failures or maintenance;
* rate-based handling in batches with yard transfers and blocking, then departure.

Strategies:

* **FIFO** and **PRIORITY**: dispatching rules.
* **OPTIMIZED**: executes a stored CP-SAT plan, preserving the berth sequence and starting
  each visit as early as possible.

Every run is checked against 14 invariants (15 with `plan_followed`); a run that fails any of
them is stored as FAILED and gets no KPIs. In experiment M3, 120 runs gave 1,680 check
evaluations and 0 failures ([m3](../experiments/m3_simulation_verification.md)). The KPI engine
([kpi_definitions.md](../mathematical_models/kpi_definitions.md)) computes about 20 indicators
with explicit time bases. An undefined KPI is null with a reason, never 0.

## 5. Optimisation (BAP / QCAP with CP-SAT)

Formulation in [bap.md](../mathematical_models/bap.md):

* **Variables:** a discrete-time model (15-minute slots) with optional berth intervals per
  vessel and crane-count choices.
* **Capacity and downtime:** `NoOverlap` per berth with closures as fixed intervals, and a
  crane capacity profile with downtime.
* **Crane identities (INTEGRATED):** linearised y/u/z variables, plus strengthening
  constraints.

The objective, in hours, is Z = α Σ wᵢ·waiting + β Σ turnaround + γ crane-hours + δ Σ lateness.

Methods:

* **FIFO, PRIORITY:** non-delay list schedules, used as baselines.
* **BAP:** berth allocation with nominal crane capacity.
* **BAP_QCAP:** berths first, then cranes (decomposition; it can only claim FEASIBLE).
* **INTEGRATED:** berths and cranes together.

Every plan is re-checked by an independent checker and re-evaluated by a common evaluator.
Infeasibility is diagnosed with assumption cores and reported, never hidden.

Benchmark ([m4](../experiments/m4_optimization_benchmark.md)):

* 10-visit instances are proven optimal in about 1 s.
* 30-visit normal instances are proven optimal in 5–13 s (2–7% better than the FIFO plan).
* Peak instances stop at the time limit, with gaps of 12–46%, yet improve Z by 11–72%.

## 6. Machine learning

Targets: waiting time (regression) and congestion risk (LOW < 1 h ≤ MEDIUM < 12 h ≤ HIGH).

**Features are computed point-in-time** by replaying the event log up to each arrival. A test
ensures that removing all future events leaves the features unchanged. An ablation shows that
a leaky feature set would have looked 30% better.

**Data and split:** 80 synthetic 30-day episodes with demand regimes, split chronologically at
episode boundaries into train, validation and test.

**Candidates:** mean, majority and queue-rule baselines; linear or logistic regression;
Random Forest; XGBoost. Selection uses the validation set only.

Test results ([m5](../experiments/m5_ml_evaluation.md)):

| Task | Selected model | Test metric [95% bootstrap CI] | vs best baseline (paired) |
|---|---|---|---|
| Waiting time | Random Forest | MAE 0.675 h [0.493, 0.886], R² 0.75 | ΔMAE −0.253 h [−0.429, −0.062] |
| Congestion risk | XGBoost | macro-F1 0.809 [0.739, 0.873] | Δ +0.127 [+0.026, +0.228] |

Honest reading:

* For the risk task, logistic regression (0.836) and Random Forest (0.830) scored higher on
  test, but their intervals overlap. The choice was not revised after looking at the test set.
* Errors grow under demand levels never seen in training (×3 demand gives about 5× MAE).

The models are trained on synthetic data only, and every response says so.

## 7. Digital twin

The twin is a state model (vessels, berths, cranes, yard, queue) with strict state machines and
invariants. A replayer builds checkpoints from a run's events, so any instant can be
reconstructed in milliseconds. Playback sessions offer play, pause, step and speed.

The UI shows:

* a schematic 2D SVG terminal (quay, berths, cranes, queue, yard gauge);
* a text alternative and the event feed;
* deep links to an instant.

It is a replay of simulated time, not a live connection to a terminal
([digital_twin.md](../architecture/digital_twin.md)).

## 8. Web application

Eight pages:

* **Executive Overview:** KPIs, rule-based alerts, trend, health.
* **Port Operations:** CRUD for 8 entities, with server-side rules and messages.
* **Digital Twin.**
* **AI Prediction:** registry, training, metrics, predictions vs outcomes.
* **Optimization Center:** methods, weights, statuses and gaps, Gantt charts, comparison.
* **Simulation & What-if Lab:** replications with common seeds and paired t-intervals.
* **Performance Analytics:** run comparison, replication groups, time series, CSV export.
* **Data & Configuration:** generate, preview, validate, lock or baseline, CSV import and export.

The charts follow a validated colour-vision-safe palette and offer a table view. Every page is
covered by component tests, and an end-to-end test runs the full workflow in a real browser
([frontend.md](../architecture/frontend.md)).

## 9. Integration and validation (Milestone 8)

**Integration.**

* A stored plan can be executed by the simulation (strategy OPTIMIZED), and the simulation's
  disturbances apply to it. This closes the loop optimiser → simulation → KPIs → twin and ML.
* The Simulation Lab can be opened from any plan.

**Testing** ([testing.md](../testing.md)):

* backend unit and integration tests on SQLite and PostgreSQL, including migrations
  up, down and up;
* frontend component tests;
* one Playwright end-to-end test on a fresh database;
* performance tests.

**Strategy comparison** ([m8_strategy_comparison.md](../experiments/m8_strategy_comparison.md)):
9 datasets, two settings, 10 paired replications.

* In the planning model, CP-SAT beats the FIFO plan by 2–72%.
* Executed in the stochastic simulation:
  * weighted waiting is significantly lower on 1 dataset, higher on 2, and not significantly
    different on 6;
  * turnaround is longer on 8 of 9.

The plan's fixed crane counts and rigid sequence lose against dynamic crane reallocation
under disturbances. This is the project's main methodological lesson: **evaluate optimised
plans in a model richer than the one used to compute them**. The experiment also exposed, and
led to fixing, a plan-execution bug (closure check with mean productivity).

**Performance** ([m8_performance.md](../experiments/m8_performance.md)):

* A 1,000-visit year simulates, verifies and evaluates in about 0.6 s.
* The API answers reads in under 10 ms. A stored simulation run takes about 0.26 s.
* CP-SAT is the scaling limit: 30 normal visits are proven optimal in about 13 s, while 42 peak
  visits and 100 normal visits stop at the 30 s limit (gaps 11–46%).

## 10. Deployment and demonstration (Milestone 9)

* **Production:** one Vercel project serving the React build and the FastAPI API on one
  origin, with Neon PostgreSQL; writes protected by an operator token, bounded jobs, migrations
  run as a controlled step ([deployment.md](../deployment.md)).
* **Local:** a Windows desktop launcher, or uvicorn + Vite on SQLite or PostgreSQL.
* **Demo:** `scripts/demo.py` builds a reproducible demo through the API in about 80 s
  ([demo.md](../demo.md)): 3 datasets, plans, 45 verified runs, trained models and
  predictions.

## 11. Limitations

* **Synthetic data.** Results compare strategies inside the model, and nothing is calibrated
  on real operations. Weights, productivities and demand are assumptions.
* **Simplifications.**
  * The yard is aggregate: no stacking or reshuffles.
  * Crane travel and non-crossing are not modelled.
  * Trucks, gates and pilots are reduced to rates and delays.
* **Scale.** CP-SAT does not scale to large horizons without rolling horizons or
  decomposition. Peak plans are not proven optimal.
* **Prototype.**
  * Access control is a single shared operator token: in production, reads are public and
    every write needs the token. There are no user accounts, no roles and no per-user audit
    trail; anyone holding the token is an administrator.
  * Rate-limit counters and the Digital Twin replay cache are kept per process (per function
    instance on Vercel), so concurrent instances do not share rate limits. In production,
    playback sessions and trained-model files are shared through PostgreSQL.
  * Jobs run synchronously inside the request, bounded to fit the 300 s function limit
    (60 s per solver phase, 40 training episodes). There is no background queue.

## 12. Future work

1. **Rolling-horizon re-planning** inside the simulation: re-optimise when arrivals or crane
   states deviate. This is the direct answer to the M8-1 result.
2. Plan execution with **dynamic crane reallocation** on top of the planned berth sequence.
3. Stochastic or robust BAP: buffers, scenario-based objectives.
4. Calibration and validation on real AIS and terminal data, if access is ever granted.
5. Background jobs (Celery), user accounts through an identity provider (OIDC) with roles,
   and a per-user audit trail.

## 13. Reproducibility

| What | How |
|---|---|
| Datasets | generator version, profile and seed stored with each dataset |
| Simulations | seed and full configuration stored with each run; `SeedSequence` streams per concern |
| Plans | stored with solver status, gap and parameters; parallel CP-SAT is not bit-reproducible, so plans are stored |
| ML | episode seeds, split specification, data fingerprint, hyper-parameters and metrics in the registry |
| Experiments | `scripts/experiments/*.py`, with raw results in `docs/experiments/results/` |
| Environment | pinned Python requirements, `package-lock.json`, `.python-version`, `vercel.json` |
