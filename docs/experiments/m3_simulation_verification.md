# Experiment M3-1: simulation verification at scale

**Date:** 2026-11-28 · **Model:** terminal-des/1.0.0 · **Generator:** synthetic-generator/1.0.0

## Design

3 profiles (normal, peak, disruption) × 10 dataset seeds (0–9) × 2 strategies (FIFO,
PRIORITY) × 2 settings = **120 runs**:

* *dataset*: the dataset's own downtime, `arrival_mode = actual`;
* *stress*: additional stochastic crane failures (MTBF 60 h) and ETA + N(0, 3 h) arrivals.

Each run went through the 14 verification checks of `verification.py`.

## Results

| Quantity | Value |
|----------|-------|
| Runs | 120, all `ended_by = completed` |
| Check evaluations | 1,680 |
| **Failed checks** | **0** |
| Runtime per run | median 11.7 ms, max 29.0 ms (Python 3.14, Windows) |
| Events per run | median 1,398, max 1,971 |

Mean KPIs over the 10 seeds, *dataset* setting. These are descriptive single-run values,
**without confidence intervals** (replications and CIs come in Milestone 8):

| Profile | Strategy | Wait (h) | Turnaround (h) | Berth occ. (%) | Crane util. (%) | Crane prod. (mv/h) | Yard avg (%) | Yard peak (%) | Yard blocking (h) | Congestion (h) |
|---------|----------|---------:|---------------:|---------------:|----------------:|-------------------:|-------------:|--------------:|------------------:|---------------:|
| normal | FIFO | 0.76 | 16.02 | 21.46 | 23.03 | 24.03 | 36.28 | 80.80 | 0.20 | 1.14 |
| normal | PRIORITY | 0.76 | 16.01 | 21.45 | 23.02 | 24.05 | 36.28 | 80.80 | 0.20 | 1.14 |
| peak | FIFO | 2.74 | 18.55 | 30.71 | 32.81 | 23.74 | 51.80 | 102.65 | 0.00 | 25.12 |
| peak | PRIORITY | 2.87 | 18.66 | 30.65 | 32.81 | 23.73 | 51.90 | 102.38 | 0.00 | 27.24 |
| disruption | FIFO | 1.41 | 19.48 | 25.35 | 28.60 | 20.24 | 37.22 | 80.51 | 0.45 | 5.72 |
| disruption | PRIORITY | 1.41 | 19.50 | 25.36 | 28.59 | 20.25 | 37.21 | 80.51 | 0.45 | 6.23 |

## Interpretation (cautious)

* With these synthetic assumptions, berths are occupied about 21–31% of calendar time.
  Queues are rare, so **FIFO and PRIORITY are nearly identical**: priority ordering only
  matters when vessels actually wait.
* Under peak demand, PRIORITY slightly *increases* the mean wait. This is expected: priority
  ordering protects high-priority vessels, it does not minimise average waiting. Whether the
  difference is significant must be tested with replications (Milestone 8).
* Peak yard occupancy exceeds 100% only in the *peak* profile, which is the explicit overflow
  scenario (blocking disabled). With blocking enabled (normal, disruption), downstream
  blocking appears but stays small (≈ 0.2–0.45 h in total per run).
* Crane productivity (~24 moves/h gross; ~20 under disruption with the 0.85 multiplier) is
  consistent with the configured 20–30 moves/h nominal range minus interference losses.

These numbers describe the synthetic model only. They are not estimates for the Port of
Casablanca.

## Reproduce

```powershell
python scripts/experiments/m3_simulation_verification.py
```

Every individual run can also be reproduced via `POST /api/v1/simulations` with the same
dataset, strategy, seed and parameters.
