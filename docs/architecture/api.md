# REST API (v1)

Interactive documentation: `http://localhost:8000/api/v1/docs` (OpenAPI at `/api/v1/openapi.json`).

## Conventions

| Topic | Rule |
|-------|------|
| Base path | `/api/v1` |
| Timestamps | ISO 8601 **with timezone** (e.g. `2026-03-01T08:00:00Z`). Naive timestamps → 422. Responses are UTC. |
| Pagination | `limit` (1–500, default 50), `offset` → `{"items", "total", "limit", "offset"}` |
| Sorting | `sort=field,-other` (`-` = descending), whitelisted per entity. Unknown field → 422. `id` is always the final tie-breaker. |
| Filtering | `dataset_id` on every entity list, plus entity-specific filters (status, class, time windows, …) |
| PATCH | Partial update. The payload is merged with the stored row and re-validated in full. |
| Errors | `{"error": {"code", "message", "request_id", "details"}}`. No stack traces or SQL are ever returned. |

| Status | `code` | When |
|--------|--------|------|
| 404 | `not_found` | Unknown id or route |
| 409 | `dataset_locked` | Mutation of a locked or baseline dataset |
| 409 | `conflict` / `integrity_error` | Duplicate name, deleting a referenced row, DB constraint |
| 422 | `validation_error` | Schema validation (types, ranges, timeline) |
| 422 | `business_rule_violation` | Berth too short/shallow, overlap, crane unavailable, yard capacity, … |
| 422 | `dataset_invalid` | Generated dataset failed validation (details list the errors; nothing stored) |

## Endpoint groups

| Group | Endpoints |
|-------|-----------|
| Health | `GET /health`, `/health/live`, `/health/ready` |
| Datasets | `GET/POST /datasets`, `GET/PATCH/DELETE /datasets/{id}`, `POST /datasets/{id}/validate`, `GET /datasets/{id}/export/{entity}.csv`, `POST /datasets/{id}/import/{vessels\|vessel-visits}` (body: `text/csv`) |
| Data generation | `GET /data-generation/profiles`, `POST /data-generation/preview` (nothing stored), `POST /data-generation` |
| Terminal CRUD | `/vessels`, `/vessel-visits`, `/berths`, `/cranes`, `/yard-zones` |
| Operations CRUD | `/berth-assignments`, `/crane-assignments`, `/maintenance-events`, `/yard-events` |
| Digital twin (M6) | `GET /digital-twin/layout`, `GET /digital-twin/state` (`run_id`, `time_h`), `GET /digital-twin/timeline`, `POST /digital-twin/sessions`, `GET /digital-twin/sessions/{id}`, `POST /digital-twin/sessions/{id}/control`, `DELETE /digital-twin/sessions/{id}` |
| Predictions (M5) | `POST /predictions/models/train`, `GET /predictions/models` (filters `task`, `active`, `training_run`), `GET /predictions/models/{id}`, `POST /predictions/models/{id}/activate`, `POST /predictions` (point-in-time features), `POST /predictions/simulation-runs/{run_id}`, `GET /predictions` |
| Optimisations (M4) | `POST /optimizations` (method `FIFO`, `PRIORITY`, `BAP`, `BAP_QCAP`, `INTEGRATED`), `GET /optimizations` (filters `dataset_id`, `method`, `solver_status`), `GET /optimizations/{id}`, `GET /optimizations/{id}/kpis`, `DELETE /optimizations/{id}` |
| Simulations (M3) | `POST /simulations` (run + verify + store), `GET /simulations` (filters `dataset_id`, `status`, `strategy`), `GET /simulations/{id}` (with KPIs), `GET /simulations/{id}/kpis`, `GET /simulations/{id}/events` (filters `event_type`, `visit_code`, `from_h`, `to_h`), `GET /simulations/{id}/timeseries` (`bucket_h` 0 < b ≤ 168, default 24; M7), `DELETE /simulations/{id}` |

Each CRUD group provides `GET` (list), `POST`, `GET /{id}`, `PATCH /{id}` and `DELETE /{id}`.
Together with the 7 simulation, 5 optimisation, 7 prediction and 7 digital-twin operations, the API has 85 operations.

`GET /simulations/{id}/timeseries` replays the stored event log into fixed buckets of simulated time: moves, arrivals,
departures, time-weighted average queue / occupied berths / cranes down, maximum queue and yard occupancy at the end of
each bucket. Summed over the buckets, moves equal the run's `throughput_moves` KPI (tested).

Prediction responses always include `limitations` (synthetic training data, no real-data
validation). `POST /predictions` returns 409 until a model has been trained, and 422 for
physically impossible feature values.

`POST /optimizations` body: `{"dataset_id", "method", "parameters": {...}}`, where `parameters` can
override any `PlanningConfig` field (weights, slot length, horizon, time limit, …). A run whose
solver proves infeasibility is still `COMPLETED` (the run worked) with `solver_status = INFEASIBLE`,
no plan, no objective and a `diagnostics` list. A solver plan rejected by the feasibility
checker gives `status = FAILED` and is never returned as a plan.

`POST /simulations` body: `{"dataset_id", "strategy": "FIFO"|"PRIORITY"|"OPTIMIZED", "seed", "parameters": {...}, "optimization_run_id"}`.
`optimization_run_id` is required by, and only allowed with, `OPTIMIZED`. The run must belong
to the same dataset and have a plan (`has_solution`), otherwise HTTP 422; an unknown run gives
404. The plan itself (`parameters.plan`) is never accepted from the client.
`parameters` can override any field of `SimulationConfig` (see OpenAPI schema `SimulationParameters`).
Responses: 201 with the run (status `COMPLETED`, or `FAILED` if verification failed), 404 for an
unknown dataset, 422 for invalid parameters or a dataset that cannot be simulated (e.g. a vessel
that fits no berth). A rejected request creates no run.

## Examples (PowerShell)

```powershell
$b = "http://localhost:8000/api/v1"
# Generate a dataset (seeded, validated, stored)
Invoke-RestMethod -Method Post "$b/data-generation" -ContentType "application/json" `
  -Body '{"name": "Baseline normal", "profile": "normal", "seed": 42}'
# Make it the locked baseline
Invoke-RestMethod -Method Patch "$b/datasets/1" -ContentType "application/json" -Body '{"is_baseline": true}'
# Ten visits with the latest ETA
Invoke-RestMethod "$b/vessel-visits?dataset_id=1&sort=-eta&limit=10"
# CSV export
Invoke-WebRequest "$b/datasets/1/export/vessel-visits.csv" -OutFile visits.csv
```

Simulations run synchronously (≈ 10–30 ms for 30–42 visits). Optimisation and training are
also synchronous: they are bounded by `time_limit_s` and take about 25 s respectively. There
are no job ids or status polling: a job queue (Celery) is not implemented.
Dataset generation is also synchronous: 30 visits take about 0.2 s, and 500 visits
take about 1.6 s on PostgreSQL including persistence.
