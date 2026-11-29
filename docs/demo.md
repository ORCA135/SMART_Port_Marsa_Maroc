# Reproducible demonstration

## Build the demo data

With the API running (`docker compose up`, or uvicorn locally):

```bash
python scripts/demo.py                    # or: docker compose exec backend python scripts/demo.py
python scripts/demo.py --reset            # delete the demo datasets first, then rebuild
```

Options: `--api URL` (default `http://127.0.0.1:8000/api/v1`), `--episodes N` (ML training,
default 24, minimum 12), `--time-limit S` (CP-SAT seconds per phase, default 20).

The script only uses the public API, and it refuses to run twice unless you pass `--reset`.
On a fresh PostgreSQL database it took 81 s (Windows laptop, 8 cores). It creates:

| Dataset | Profile, seed | Role |
|---|---|---|
| `demo-normal-42` | normal, 42 | made the **locked baseline** |
| `demo-peak-7` | peak, 7 | congestion |
| `demo-disruption-3` | disruption, 3 | maintenance and failures |

For each dataset it then creates:

* FIFO, PRIORITY and CP-SAT INTEGRATED plans;
* 15 verified simulation runs: FIFO, PRIORITY and OPTIMIZED (the CP-SAT plan) × 5 common
  seeds, with arrival noise (σ = 3 h) and extra crane failures (MTBF 150 h).

It also trains and activates ML models, predicts every visit of one run, and finishes with a
comparison table computed from the stored KPIs.

Reproducibility:

* Generation, simulations and training are seeded: FIFO and PRIORITY rows are identical on
  every rebuild.
* CP-SAT runs with parallel workers under a wall-clock limit, so the OPTIMIZED plans, and
  therefore their rows, can differ slightly between machines and runs. On the same machine
  the average wait changed from 0.45 to 0.44 h between two rebuilds.

## Suggested walkthrough (about 10 minutes)

1. **Executive Overview**: KPIs of the latest verified run, rule-based congestion alerts that
   quote their KPI, daily throughput trend, platform health. Point out the permanent
   *Synthetic data* badge.
2. **Data & Configuration**: the three datasets. Open `demo-normal-42`: locked baseline,
   validation report, entity counts, CSV exports, the stored generation assumptions. Try
   **Delete**: it is disabled for the locked baseline.
3. **Port Operations**: browse vessels and visits of `demo-peak-7`. Try to delete a vessel
   that has visits: the database refuses and the page shows why. Then open `demo-normal-42`:
   it is read-only, because it is the locked baseline.
4. **Optimization Center**: select `demo-peak-7` and open the INTEGRATED run. Show the solver
   status (TIME_LIMIT with its gap; nothing is presented as optimal unless it was proven),
   the objective terms, the −% vs the FIFO plan, and the berth and crane Gantt charts. Click
   **Test this plan in the Simulation Lab**.
5. **Simulation & What-if Lab**: scenario A = FIFO, scenario B = OPTIMIZED (preselected).
   Run 5 replications and read the paired 95% intervals. Then try the *Frequent crane
   failures* preset.
6. **Performance Analytics**: the replication groups pool each strategy's five seeds into
   confidence intervals, labelled by what differs (e.g. `plan_source`). Show the time
   series and the CSV export.
7. **Digital Twin**: replay an OPTIMIZED run. Play, pause, step through events and move the
   time slider. Copy a deep link (`?run=…&t=…`).
8. **AI Congestion Prediction**: the model registry with test metrics and bootstrap
   intervals, the confusion matrix and permutation importances, then predictions vs simulated
   outcomes for a run. The limitations panel always stays visible.

## Key messages for the defence

* Every number on screen comes from a stored, verified computation. No KPI is hard-coded,
  and undefined KPIs are shown as "—" with a reason.
* The optimizer beats the planning-model FIFO baseline by 2–72%. Executed inside the
  stochastic simulation, the gain mostly disappears: a fixed crane count per vessel is a
  weakness against dynamic crane reallocation and disturbances (experiment M8-1). This
  motivates rolling-horizon re-planning.
* All data is synthetic, and the platform says so everywhere.
