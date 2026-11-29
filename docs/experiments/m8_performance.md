# Experiment M8-2: performance

Measured on Windows-11-10.0.26200-SP0, CPU "Intel64 Family 6 Model 170 Stepping 4, GenuineIntel", Python 3.14.5. These are one
machine's timings. They show orders of magnitude and scaling, not guarantees. Raw results:
`results/m8_performance.json`.

Reproduce:
`python scripts/experiments/m8_performance.py` for the engines. For the API, start a server
and run `python scripts/experiments/m8_performance.py --api http://127.0.0.1:8000/api/v1 --skip-engines`.

## Engines (in-process, no database)

Synthetic `normal` profile, seed 1. The horizon grows with the number of visits (1 visit/day)
up to 365 days, so the 1000-visit case is about 2.7× denser. Simulations add extra crane
failures (MTBF 150 h). Every run passed all verification checks.

| Visits | Days | Events | Generate (s) | Validate (s) | Simulate (s) | Verify (s) | KPIs (s) | Twin build (s) | Twin state (ms) | CP-SAT INTEGRATED (30 s limit) |
|---|---|---|---|---|---|---|---|---|---|---|
| 30 | 30 | 1,208 | 0.015 | 0.001 | 0.022 | 0.001 | 0.0006 | 0.005 | 0.6 | 12.9 s (OPTIMAL, gap 0%) |
| 100 | 100 | 4,204 | 0.010 | 0.003 | 0.037 | 0.002 | 0.0009 | 0.017 | 0.7 | 30.1 s (TIME_LIMIT, gap 11%) |
| 300 | 300 | 12,993 | 0.038 | 0.010 | 0.131 | 0.015 | 0.0029 | 0.220 | 2.1 | not run |
| 1000 | 365 | 41,848 | 0.114 | 0.034 | 0.511 | 0.057 | 0.0113 | 1.513 | 6.9 | not run |

* Generation, validation, simulation, verification and KPIs scale about linearly with the
  number of events. A 1,000-visit year simulates, verifies and evaluates in about 0.6 s.
* The twin replay is built once per run, then cached. It is superlinear: 1.5 s for 42k events,
  because checkpoints deep-copy a state that grows with the number of visits. A state lookup
  stays under 10 ms. Lighter checkpoints are possible future work.
* CP-SAT is the limiting component: 30 visits solve to proven optimality in about 13 s, and 100
  visits reach the time limit with an 11% gap. Larger instances need rolling horizons or
  decomposition. The FIFO/PRIORITY heuristics take milliseconds.

## HTTP API (uvicorn, PostgreSQL 16, same machine)

A dataset of 30 visits, generated for the measurement and deleted afterwards. Each request was
repeated 30 times, one after another (no concurrency).

| Request | p50 (ms) | p95 (ms) | max (ms) |
|---|---|---|---|
| `GET /health` | 5.7 | 6.9 | 7.0 |
| `GET /datasets (list)` | 6.5 | 8.6 | 16.5 |
| `GET /vessels?dataset_id (page of 50)` | 7.2 | 8.4 | 10.7 |
| `POST /simulations (30 visits, run+verify+store)` | 256.2 | 401.5 | 463.5 |
| `GET /simulations/{id}` | 3.3 | 4.1 | 5.5 |
| `GET /simulations/{id}/timeseries` | 16.7 | 36.1 | 152.6 |
| `GET /digital-twin/state (cached replay)` | 3.7 | 5.3 | 62.5 |
| `POST /optimizations FIFO` | 26.5 | 29.6 | 137.2 |

* Reads answer in single-digit milliseconds. The twin state comes from the in-memory replay cache.
* `POST /simulations` takes about 0.26 s, against about 0.02 s for the engine. The difference is
  storing about 1,200 events, the KPIs and the summary. That is acceptable for an interactive
  what-if lab (the Lab sends replications one after another).
* Not measured: concurrent load. The API is a single synchronous worker in development mode.
  Production would run several uvicorn workers, and could offload long jobs (training,
  planning) to the optional Celery queue.

## Frontend

Production build: about 361 kB of JavaScript for the shell (114 kB gzipped). Each page is a
separate chunk of 10–17 kB, and the chart library chunk (424 kB, 120 kB gzipped) loads only on
pages with charts. The end-to-end test runs the whole workflow in about 33 s, most of it
CP-SAT and training.
