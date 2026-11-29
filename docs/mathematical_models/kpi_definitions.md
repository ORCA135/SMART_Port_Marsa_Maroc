# KPI definitions (Milestone 3)

Code: `analytics/kpi_engine.py`. Input: any `KPIInput` (currently built from a simulation
result). Window `[0, T]` in simulated hours, where `T` is the end of the run.

**Time bases.** Calendar time = `T` per resource. Available time = `T −` downtime or closure
time (overlapping windows merged, clipped to the window). Operating time = time a resource
is occupied or assigned.

**Undefined values** (zero denominator, no eligible vessel) are returned as `null` with
`details.reason`, never as 0. **Incomplete horizon:** vessels not yet departed at `T` are
excluded from completion-based KPIs and counted in `vessels_in_system_at_end`. Vessels still
waiting at `T` are reported as `censored_still_waiting`.

| Metric | Unit | Formula | Denominator / population |
|--------|------|---------|--------------------------|
| `vessels_arrived` | vessels | count(arrival ≤ T) | — |
| `vessels_completed` | vessels | count(departed) | — |
| `vessels_in_system_at_end` | vessels | arrived − departed | — |
| `avg_waiting_time_h` | h | mean(berth_start − arrival) | vessels that obtained a berth |
| `max_waiting_time_h` | h | max(berth_start − arrival) | idem |
| `waiting_vessel_count` | vessels | #(wait > 1 min) + #(still waiting at T) | — |
| `avg_turnaround_time_h` | h | mean(departure − arrival) | completed vessels |
| `total_turnaround_time_h` | h | Σ(departure − arrival) | completed vessels |
| `avg_service_time_h` | h | mean(handling_end − handling_start) | completed vessels |
| `berth_occupancy_rate_pct` | % | Σ occupied time / (n_berths × T) | calendar time |
| `berth_occupancy_available_pct` | % | Σ occupied time / Σ (T − closure time) | available time |
| `crane_utilization_pct` | % | Σ assigned time / Σ (T − downtime) | available time |
| `crane_utilization_calendar_pct` | % | Σ assigned time / (n_cranes × T) | calendar time |
| `crane_productivity_moves_per_hour` | moves/h | total moves / Σ crane assigned hours | gross: includes interference and yard blocking |
| `berth_productivity_moves_per_hour` | moves/h | moves of completed vessels / Σ their handling time | completed vessels |
| `throughput_moves` | moves | Σ moves handled in [0, T] | — |
| `yard_occupancy_avg_pct` | % | time-weighted mean occupancy / capacity | calendar time |
| `yard_occupancy_peak_pct` | % | max occupancy / capacity | — |
| `yard_blocking_time_h` | h | Σ time discharge waited for yard space | all vessels |
| `avg_queue_length` | vessels | time-weighted mean number waiting for a berth | calendar time |
| `max_queue_length` | vessels | max queue length | — |
| `congestion_duration_h` | h | time with queue length ≥ threshold (default 2) | calendar time |
| `observation_window_h` | h | T | — |

Notes:

* "Occupied" berth time runs from berth allocation to departure, so it includes mooring and
  unberthing. Crane "assigned" time includes interference losses and any yard-blocked time.
  High utilisation alone is therefore **not** evidence of a bottleneck: bottleneck detection
  (queue growth, blocking, waits) is planned separately.
* Every KPI row carries its formula and time basis in `details`.
* A single run gives point values. Means, standard deviations and confidence intervals over
  replications are part of the scenario engine (Milestone 8).
