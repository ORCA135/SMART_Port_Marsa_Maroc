# Scope, assumptions and scientific honesty rules

## Nature of the data

- The terminal is **synthetic** and only *inspired by* the Port of Casablanca / Marsa Maroc.
- No parameter in this repository represents real capacity, productivity or traffic of that port.
- The digital twin is driven by simulation events, not by live industrial data feeds.
- The UI permanently shows a **"Synthetic data"** label, and the health API returns a `data_notice`.

## Initial demonstration parameters (assumptions, configurable)

Implemented in `intelligence/synthetic/config.py` (`TerminalConfig`, validated, overridable per dataset through the API). Full details: [synthetic_data_generator.md](synthetic_data_generator.md).

| Parameter | Initial value |
|-----------|---------------|
| Berths | 3 |
| Quay cranes | 6 |
| Vessel visits generated | 30 |
| Simulation horizon | 30 days |
| Containers per vessel | 300–1500 |
| Nominal crane productivity | 20–30 moves/hour |
| Yard capacity | 5000 containers |
| Yard zones | 4 × 1250 containers |
| Import dwell / export lead time | U(1, 4) days / U(0.5, 2.5) days (calibrated, see experiment M2-1) |
| Initial yard backlog | 25% of capacity, cleared over 4 days |
| Berths | 350 m / 14.0 m, 300 m / 12.5 m, 250 m / 11.0 m (length / depth) |
| Safety margins | length +10 m, under-keel clearance 1.0 m |
| Cranes per vessel | 1 to 3, one crane per 70 m of vessel length; interference 1.00 / 0.95 / 0.90 |
| Arrival deviation | ATA = ETA + N(0, 3 h) |

## Rules applied throughout the project

1. No hard-coded KPI or result is ever displayed as real. When nothing has been computed, the UI shows an empty state.
2. Solver outcomes are reported with their true status (OPTIMAL, FEASIBLE, INFEASIBLE, UNKNOWN, TIME_LIMIT). An infeasible model is never presented as a solution.
3. ML models trained on synthetic data only demonstrate that they learned the synthetic assumptions. This limitation is shown wherever predictions are shown.
4. Every simulation or optimisation run stores its parameters, random seed and model/algorithm versions.
5. Baseline data is never overwritten by scenario runs.
6. High utilisation alone is never treated as proof of a bottleneck.

## Known limitations (Milestone 2)

* The yard model has no feedback: gate-out does not accelerate when the yard is full. Over
  long horizons (e.g. 300 days) random arrival clusters can therefore exceed the
  5000-container yard. Such datasets are rejected, never silently accepted
  (see `docs/experiments/m2_yard_calibration.md`).
* Generated operations come from a greedy FIFO rule with downtime known in advance. They are
  plausible synthetic *history*, not an optimal or simulated plan.
* Discrete berths only (one vessel per berth). No crane non-crossing constraints yet.
