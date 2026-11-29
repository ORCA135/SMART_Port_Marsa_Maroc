# Frontend (Milestone 7)

React 19 + TypeScript (strict) + Vite, Tailwind 4, React Router 8, TanStack Query 5, Zustand 5,
Recharts 3 (time series only). Every value on screen comes from the backend API. Before data
exists, a page shows an empty state explaining how to create it.

## Pages and the endpoints they use

| Page (route) | Reads | Writes |
|---|---|---|
| Executive Overview (`/`) | `GET /health`, `GET /simulations` (latest COMPLETED), `GET /simulations/{id}`, `GET /simulations/{id}/timeseries` | — |
| Port Operations (`/operations`) | list endpoints of the 8 entity groups (server-side sort and pagination) | `POST` / `PATCH` (changed fields only) / `DELETE` on the same groups |
| Digital Twin (`/digital-twin`) | `/digital-twin/*` (Milestone 6) | twin sessions |
| AI Congestion Prediction (`/predictions`) | `GET /predictions/models`, `GET /simulations?status=COMPLETED` | `POST /predictions/models/train`, `POST /predictions/models/{id}/activate`, `POST /predictions/simulation-runs/{id}` |
| Optimization Center (`/optimization`) | `GET /optimizations`, `GET /optimizations/{id}` | `POST /optimizations` |
| Simulation & What-if Lab (`/simulation`) | `GET /optimizations` (plans for OPTIMIZED) | `POST /simulations` (one per seed and scenario; `optimization_run_id` for OPTIMIZED). Deep link `/simulation?plan={id}` preselects scenario B = OPTIMIZED with that plan, against FIFO. |
| Performance Analytics (`/analytics`) | `GET /simulations`, `GET /simulations/{id}`, `GET /simulations/{id}/timeseries` | — (CSV export is built in the browser from the displayed values) |
| Data & Configuration (`/configuration`) | `GET /datasets`, `GET /datasets/{id}`, `GET /data-generation/profiles`, CSV export links | `POST /data-generation/preview`, `POST /data-generation`, `POST /datasets`, `PATCH /datasets/{id}`, `POST /datasets/{id}/validate`, `POST /datasets/{id}/import/{entity}`, `DELETE /datasets/{id}` |

## Structure

```
frontend/src/
  services/   apiClient.ts (fetch wrapper, error envelope -> ApiError with details), resources.ts (typed endpoints)
  store/      datasetStore.ts (selected dataset, persisted in localStorage), uiStore.ts
  lib/        stats.ts (mean, sd, Student-t CI, paired differences), alerts.ts (rule-based alerts)
  components/ common/ui.tsx (buttons, ErrorBanner, Modal, Field, Tabs, DataTable), DatasetPicker,
              charts/charts.tsx (TimeChart, MeterList), gantt/Gantt.tsx, maps/ (twin SVG)
  pages/      one folder per page; each page is a lazily loaded chunk
  test/       renderApp (memory router), mockApi (URL-routed fetch mock with the backend error envelope)
```

**Errors.** The backend's `{"error": {code, message, request_id, details}}` envelope becomes an
`ApiError`. `ErrorBanner` shows the message, up to 12 details (validation `loc` paths, CSV row
numbers, business-rule codes) and the request id. Stack traces are never shown, because the
backend never returns them.

**Locked datasets.** In Port Operations, create, edit and delete buttons are hidden or disabled
for a locked dataset. The backend still enforces the lock (HTTP 409, code `dataset_locked`); the UI does not replace it.

## Statistics (Simulation Lab, Analytics)

- 95% confidence interval of a mean: `mean ± t(0.975, n−1) · sd / √n`, with sample standard
  deviation (n − 1). t quantiles are tabulated for df = 1…30. Above 30, a conservative step
  (2.00 / 1.98 / 1.96) is used.
- Scenario comparison uses **common random numbers**: replication *i* of A and of B use the same
  seed. The Lab reports the paired difference B − A with its t-interval. "differs" means the
  interval excludes 0, for this synthetic model only.
- With n = 1 no interval is shown. With n = 2 the interval is very wide (t = 12.71), and the page says so.
- Analytics pools runs into a *replication group* when dataset, strategy and the whole stored
  configuration are equal except the seed. Each group is labelled with the parameters that differ
  between groups.

## Alert rules (Executive Overview, Analytics)

The rules are applied to the KPIs of one stored run. An undefined KPI (null with a reason) never triggers a rule.

| Alert | Rule | Level |
|---|---|---|
| Average waiting | `avg_waiting_time_h ≥ 1` h (MEDIUM boundary of the ML risk classes) | warn; danger if `≥ 12` h (HIGH boundary) |
| Berths are the bottleneck | `berth_occupancy_rate_pct ≥ 85` | warn |
| Cranes heavily loaded | `crane_utilization_pct ≥ 85` (of available time) | warn |
| Yard peak | `yard_occupancy_peak_pct ≥ 90` | warn; danger if `≥ 100` |
| Yard blocked discharge | `yard_blocking_time_h > 0` | danger |
| Persistent queue | `congestion_duration_h / observation_window_h ≥ 0.25` | warn |
| Vessels left at the end | `vessels_in_system_at_end > 0` | warn |

The 85 / 90 / 25% thresholds are presentation choices, not calibrated port standards. They live
in `ALERT_THRESHOLDS` and can be changed in one place.

## Charts

- Palette: the first three categorical slots of the dataviz reference palette
  (`#257de0`, `#f47230`, `#00b894`). They were validated with the palette validator on the
  light surface: all checks pass. Orange and aqua are below 3:1 contrast, so every multi-series
  chart has a text legend, and each chart has a "Show table" view with the exact values.
- At most three series per chart, one y-axis, no dual axes.
- Gantt (Optimization Center): one lane per berth (light bar = mooring to departure, dark =
  cargo handling) and one lane per crane when the method assigns crane identities (BAP_QCAP,
  INTEGRATED). The scale is 4 px per simulated hour, with horizontal scrolling. Each bar is
  focusable and has a text description.

## Tests

End-to-end: `npm run test:e2e` (Playwright, `e2e/workflow.e2e.ts`) drives the whole workflow on
a fresh database in the locally installed Edge. See [testing.md](../testing.md).

`npm test` (Vitest + Testing Library). Each page has tests that render it inside the real router
against a URL-routed fetch mock, which returns the backend's error envelope for failures. They
check:

- the request bodies sent;
- displayed values, including dashes for undefined KPIs;
- server error explanations;
- locked-dataset behaviour;
- confirmation before deletion.

Pure helpers (statistics, alerts, Gantt geometry, CSV, grouping) have their own unit tests.

## Known limitations

- Training and optimisation requests are synchronous, so the page waits until the backend
  answers (bounded by the solver time limit; training time grows with the number of episodes).
- Replications are sent one after another from the browser. Closing the tab stops the
  remaining ones; finished runs stay stored.
- The configuration editor is raw JSON. The server validates it fully and reports the exact
  field path on error, but there is no per-field form.
- Times in forms are entered and shown in UTC.
