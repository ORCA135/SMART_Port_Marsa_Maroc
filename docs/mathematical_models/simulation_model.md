# Discrete-event simulation model (Milestone 3)

Code: `intelligence/simulation/` (SimPy 4.1, framework-independent).
Model version stored with every run: `terminal-des/1.0.0`.

## Time

* Unit: **hours** (float), measured from the dataset epoch `datasets.start_time` (UTC).
* Persisted events carry `sim_hours` and `sim_time = epoch + sim_hours`, the simulated
  instant. Neither is real wall-clock time. Run timestamps (`started_at`, `finished_at`) are
  real time and are kept in separate fields.
* A run ends when every vessel has departed (`ended_by = completed`), or at the cut-off
  `max_time_h` (default 3 × dataset horizon, `ended_by = cutoff`). The KPI window is `[0, T]`
  with `T` = end time.

## Process flow (one SimPy process per visit)

```
VESSEL_ARRIVAL → WAITING_FOR_BERTH → BERTHING_START → BERTHING_COMPLETE
  → CRANE_ASSIGNED → HANDLING_START → YARD_TRANSFER (discharge batches, then load batches)
  → HANDLING_COMPLETE → VESSEL_DEPARTURE
```

Resource and land-side processes: `CRANE_DOWN/UP` (dataset maintenance and failures, plus
optional stochastic failures), `BERTH_CLOSED/REOPENED`, `GATE_IN` (export lots),
`GATE_OUT` (import lots after dwell, initial backlog), `YARD_BLOCKED/UNBLOCKED`,
`EXPORT_WAIT/READY`, `SIMULATION_END`.

## Arrivals

`arrival_mode`: `actual` (ATA if the dataset has it, otherwise ETA; default), `scheduled`
(ETA), or `scheduled_with_noise` (ETA + N(0, σ), drawn by the simulation).

## Berths

* Discrete berths, one vessel each. Compatibility: `length + margin ≤ berth length` and
  `draft + UKC ≤ berth depth`.
* Queue order: **FIFO** = `(arrival, input order)`; **PRIORITY** = `(priority, arrival, input order)`;
  **OPTIMIZED** = planned berth start (see below). Non-preemptive.
* Dispatch is triggered by an arrival, a departure or a reopening. The queue is scanned in
  order, and each vessel takes the smallest free compatible berth (best fit). A vessel that
  fits no free berth does not block smaller vessels behind it (first-fit).
* Closures are known in advance: a berth is not allocated if its next closure starts before
  the vessel's *expected* departure (berthing + nominal handling with the desired cranes at
  mean productivity + unberthing). An actual overrun into a closure is logged
  (`closure_overruns`) and the closure effectively starts late.

## OPTIMIZED strategy

Executes a stored optimisation plan (`POST /simulations` with `strategy: "OPTIMIZED"` and
`optimization_run_id`). The plan is loaded on the server from the optimisation run of the same
dataset; it is never accepted from the client. It must cover exactly the dataset's visits,
use AVAILABLE berths, and fit each vessel on its planned berth; otherwise the request gets
HTTP 422.

* **Berth and order**: a visit may only take its planned berth, and only after every visit
  planned before it on that berth has berthed. Execution is *sequence-preserving, earliest
  start*: no waiting for the planned clock time. Disturbances shift the plan to the right but
  never reorder it.
* **Cranes**: the visit requests the planned number of cranes. Its planned crane identities
  are taken first when idle, otherwise the most productive idle cranes. Downtime interrupts
  work exactly as for the other strategies.
* **Closures**: the closure check uses the plan's own occupation window (berth start →
  departure), which the planner verified against the known closures. An actual overrun delays
  the closure and is logged, as for the other strategies.
* **Verification**: an extra check, `plan_followed`, requires every visit to use its planned
  berth, in the planned order per berth.

The plan is computed on ETAs before execution. The simulation applies its own arrival mode
(ATA, ETA or ETA + noise), productivity noise and failures, so the same seed gives the same
disturbances to FIFO, PRIORITY and OPTIMIZED (common random numbers). Experiment M8-1
([m8_strategy_comparison.md](../experiments/m8_strategy_comparison.md)) uses this to compare
the three strategies.

## Cranes

* Desired number of cranes per vessel: `clamp(floor(length / spacing), min, max)`, capped by
  the size of the pool.
* Idle working cranes are allocated immediately, most productive first. A vessel short of
  cranes waits in a deficit list, served in strategy order whenever a crane becomes idle.
* Failures and maintenance **interrupt** work at the exact downtime start. The crane leaves
  the vessel, an idle spare replaces it if one exists, and after repair the crane rejoins
  the pool.
* Not modelled (documented simplifications): crane travel between berths, non-crossing
  constraints, and taking cranes from one vessel to give to another.

## Cargo handling (rate-based)

`rate = Σ productivity(assigned cranes) × efficiency(k) × multiplier × noise` (moves/h).
`noise` is lognormal per visit (mean 1, CV `productivity_noise_cv`). Work proceeds in batches
of `handling_batch_moves`, discharge first and then load. When the crane set changes
mid-batch, `floor(rate × elapsed)` moves are committed and the batch restarts at the new
rate. At most one fractional move is lost per change.

## Yard

* Aggregate capacity: the sum of active zones (per-zone stacking is not simulated).
* Discharge and gate-in must **reserve** space first. Requests wait in a FIFO queue when the
  yard is full, so a discharging vessel is *blocked* (downstream blocking, measured as
  `yard_blocked_h`).
* Initial state: a backlog (`initial_backlog_ratio × capacity`) gated out daily over
  `initial_clearance_days`, plus export lots whose gate-in time falls before t=0.
* Export lot: `gate_batches_per_lot` gate-ins at `ETA − lead` (lead ~ U). A vessel only loads
  containers already in the yard (`EXPORT_WAIT` otherwise).
* Import lot: each discharged batch gates out after a dwell ~ U(import dwell range).
* `allow_yard_overflow` disables blocking (explicit overflow scenarios only).

## Randomness, reproducibility and isolation

* `SeedSequence(seed).spawn(3)` gives arrival noise, productivity noise and stochastic
  failures. The yard uses **one stream per visit** (`default_rng([seed, 7, visit index])`),
  so land-side times do not depend on event order.
* The same dataset, configuration and seed reproduce the event log exactly (tested). FIFO
  and PRIORITY with the same seed share arrivals, noise and land-side draws (common random
  numbers, tested).
* Each run builds a fresh `Environment`, fresh resources and a fresh log, and never mutates
  the dataset (tested through the API: dataset rows and `updated_at` unchanged).

## Verification (run after every simulation)

| Check | Meaning |
|-------|---------|
| `event_time_monotonic` | event times never decrease |
| `vessel_lifecycle_order` | arrival ≤ berthing ≤ moored ≤ handling start ≤ end ≤ departure, no gaps |
| `berth_exclusive`, `berth_compatibility`, `berth_closure_respected` | one vessel per berth; vessel fits; no berthing starts during a closure |
| `crane_exclusive`, `crane_downtime_respected`, `crane_limit_per_vessel` | one vessel per crane; no work during downtime; ≤ max cranes per vessel at any time |
| `moves_conservation`, `transfer_events_consistent` | crane moves = vessel moves; departed vessels fully handled; event quantities consistent |
| `yard_capacity`, `yard_conservation`, `yard_vessel_flows` | 0 ≤ occupancy ≤ capacity; final = initial + in − out; yard flows = quay moves |
| `vessel_conservation` | arrived = departed + still in the system |
| `plan_followed` (OPTIMIZED only) | every visit used its planned berth, in the planned order per berth |

If any check fails, the run is stored as **FAILED** with the failed check names, and **no
KPI is stored**. Additional identities are tested: Little's law (queue area = Σ waits) and
berth busy time = Σ (departure − berth start).
