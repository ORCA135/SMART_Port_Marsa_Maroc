# Frontend (Milestone 7, visual redesign after Milestone 9)

React 19 + TypeScript (strict) + Vite, Tailwind 4, React Router 8, TanStack Query 5, Zustand 5,
Recharts 3 (time series only). There is no UI component or icon library: the design system
below is built from Tailwind tokens and a few shared components. Every value on screen comes
from the backend API. Before data exists, a page shows an empty state explaining how to create it.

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

The top bar also reads `GET /health` (API status) and `GET /datasets` (the selected dataset's
name, shown on every page).

## Structure

```
frontend/src/
  index.css   design tokens (@theme), @font-face, quay rule, skeleton, reduced-motion rules
  config/     navigation.ts (sidebar entries, their groups and page titles)
  services/   apiClient.ts (fetch wrapper, error envelope -> ApiError with details), resources.ts (typed endpoints)
  store/      datasetStore.ts (selected dataset, persisted in localStorage),
              uiStore.ts (sidebar collapsed on desktop, navigation drawer open on small screens)
  lib/        stats.ts (mean, sd, Student-t CI, paired differences), alerts.ts (rule-based alerts)
  components/ layout/ (AppShell, Sidebar, TopBar, BrandMark)
              common/ui.tsx (btn, inputCls, Spinner, Notice, ErrorBanner, Modal, Field, NumberInput,
                Tabs, DataTable), Panel (+ SubHeading), PageHeader, StatusPill (+ Tag),
                EmptyState (+ Skeleton), Icon, DatasetPicker
              charts/ (TimeChart, MeterList, KpiTiles), gantt/Gantt.tsx, maps/ (twin SVG)
  pages/      one folder per page; each page is a lazily loaded chunk
  test/       renderApp (memory router), mockApi (URL-routed fetch mock with the backend error envelope)
frontend/public/fonts/   Barlow and Barlow Semi Condensed (.woff2, Latin subset) and their licence, OFL.txt
```

## Design system

The direction is a *harbour control room*: a deep-navy frame, cool steel working surfaces, and
maritime teal only where the operator acts or where something is live. All values live in the
`@theme` block of `src/index.css`. Components use the token names (`bg-navy-800`,
`text-muted`, `border-line`…), never raw hex values, so a token change applies everywhere.

### Colour tokens

| Token | Value | Role |
|---|---|---|
| `navy-950` / `900` / `800` / `700` / `600` | `#0a1d30` … `#2d5f8c` | Navigation frame, headings, primary buttons, selected states |
| `navy-300` / `200` / `100` / `50` | `#8ea4bb` … `#f1f5f9` | Secondary text on navy, gauges, table headers, insets |
| `surface`, `panel` | `#edf1f4`, `#ffffff` | Page background (cool neutral), cards |
| `line`, `line-strong` | `#d3dae1`, `#b9c4cf` | Borders and dividers, form-field borders |
| `ink`, `muted`, `steel-400` | `#0e1c2b`, `#5e6e7e`, `#8796a5` | Body text, secondary text (≥ 4.6:1 on the surface), placeholders |
| `accent-400` … `accent-700` (+ `50`, `100`) | `#3bb8b0` … `#08625e` | Teal: links, active navigation, focus ring, Play, “live” indicators |
| `ok`, `warn`, `danger` (+ `-bg`) | `#1f7a4d`, `#a15c00`, `#b42318` | Operational status only, always with an icon and a label |

Amber and red are reserved for status and are never used as chart series.

### Typography

- **Barlow** (body and interface) and **Barlow Semi Condensed** (`font-display`: page and
  section titles, KPI values, SVG labels). Both come under the SIL Open Font License 1.1 and are
  self-hosted, so there is no request to a font service and the app works offline. The fallback
  is Segoe UI / system-ui. The files cover Latin characters only, so ≤, ≥, Δ and σ render in the
  fallback font.
- Scale (tokens): `text-xs` 13 px (the smallest text in the interface), `text-sm` 14 px (body),
  `text-title` 16 px (section titles), `text-page` 28 px (page titles), `text-stat` 30 px (KPI
  values).
- Tabular and lining figures are on globally, so numbers align in tables. Monospace is used only
  for machine values: the simulated clock, request ids, latencies, JSON.
- Sentence case everywhere. There are no all-caps labels.

### The quay rule

The platform's one signature element is a chainage scale like the edge of a quay on a terminal
drawing: a navy line, minor ticks, major “bollard” ticks, and a teal mooring segment at the
origin. It appears in three places:

- under every page title (the `.quay-rule` CSS class in `PageHeader`; decorative, `aria-hidden`);
- as the time axis of the Gantt charts (navy baseline and tick marks);
- on the Digital Twin's quay, where it carries real distances: a tick every 50 m, a major tick
  every 100 m, and the quay length printed at its end.

Everything else stays quiet: one border radius per level (badges round, controls 6 px, cards
8 px, dialogs 12 px) and two elevations (`shadow-panel`, `shadow-raised`).

### Components

| Component | Variants and behaviour |
|---|---|
| `Panel` | A labelled region (`<section>` + `<h2>`). `tone="primary"` (raised, navy top edge) marks the main subject of a page, at most one per page. `flush` removes the padding. |
| `PageHeader` | Title, one-paragraph purpose, page-level controls (dataset or run picker), quay rule |
| `btn` | `primary` (navy), `secondary` (outlined), `ghost`, `danger`, `link`. `Spinner` is shown inside a busy button. |
| `inputCls`, `Field`, `NumberInput` | One field style with a teal focus ring. Width overrides use Tailwind's important modifier (`w-auto!`) because the base class sets `w-full`. |
| `StatusPill` | `ok` / `warn` / `danger` / `neutral`, each with its own glyph (status is never colour alone) |
| `Tag` | Neutral identity label (strategy, method, dataset flags), deliberately not a status colour |
| `Notice` | Non-urgent message (`info`, `warn`, `ok`): locked datasets, hints. Not an ARIA alert. |
| `ErrorBanner` | `role="alert"`: the backend's message, details and request id |
| `DataTable` | Bordered table, header band, row hover, right-aligned tabular numbers, sort markers (`aria-sort`), pagination |
| `Tabs`, `Modal` | Underlined tabs that scroll on small screens; modal dialog with focus handling, Escape, and a close icon |
| `EmptyState`, `Skeleton` | Explain what to do when no data exists; placeholders shaped like the content while it loads (`role="status"`) |
| `Icon` | One stroke icon set on a 24 px grid (1.75 stroke, round caps), about 30 glyphs, no icon library |
| `KpiTiles` | One instrument panel divided into readouts. Percent KPIs get a thin 0–100 % gauge; undefined KPIs show “—” with the engine's reason. |

### Layout, navigation and responsiveness

- Sidebar groups follow the operator's work: **Monitor** (Overview, Digital Twin, Port
  Operations), **Decide** (Optimization, Simulation Lab, Predictions), **Analyse & data**
  (Analytics, Data & Configuration). On desktop (≥ 1024 px) it can collapse to icons.
- Below 1024 px the same sidebar element becomes an off-canvas drawer, opened from the menu
  button in the top bar. It closes on Escape, on a backdrop click and after navigating. When it
  is closed it is `invisible`, so it is out of the tab order and the accessibility tree. There is
  one DOM tree for both modes, so tests see a single “Main navigation”.
- The top bar shows the page name, the selected dataset (linked to Data & Configuration), the
  permanent *Synthetic data* badge and the API status.
- Content is limited to 1,440 px. Layout grids state `grid-cols-1` explicitly, so long content
  cannot widen the page. Scroll containers are `relative`, so absolutely positioned
  screen-reader text cannot escape them. No page scrolls horizontally at 390 px. Wide tables,
  the Gantt charts and the twin schematic (minimum 720 px) scroll inside their own card.

### Motion

Motion answers the user: the drawer slides, dialogs fade and rise, buttons press, and busy
buttons spin. The only automatic animation is a short staggered reveal of the KPI readouts on
the Overview, plus a pulsing dot on the simulated clock while a replay plays.
`prefers-reduced-motion` reduces every animation and transition to 1 ms.

**Errors.** The backend's `{"error": {code, message, request_id, details}}` envelope becomes an
`ApiError`. `ErrorBanner` shows the message, up to 12 details (validation `loc` paths, CSV row
numbers, business-rule codes) and the request id. Stack traces are never shown, because the
backend never returns them.

**Locked datasets.** In Port Operations, create, edit and delete buttons are hidden or disabled
for a locked dataset, a lock icon marks the record count, and the baseline shows a warning
notice. The backend still enforces the lock (HTTP 409, code `dataset_locked`); the UI does not replace it.

## Page layouts

| Page | Primary panel | Arrangement |
|---|---|---|
| Executive Overview | Operational KPIs (instrument panel + run provenance) | Throughput trend below; congestion alerts (severity edge) and platform status in the side column; recent runs with a *Replay* link to the twin |
| Port Operations | Entity table of the selected dataset | Scrollable entity tabs, *New …* button, row actions *Edit* / *Delete* |
| Digital Twin | Terminal schematic, full width | Control deck (transport buttons, speed, time slider, simulated clock), a strip of current figures, the schematic; state details and latest events below |
| AI Congestion Prediction | Model registry | Limitations banner on top (always visible); training and per-run prediction cards in the side column; model detail with metrics, confusion-matrix heatmap and permutation importances |
| Optimization Center | Result of the selected planning run | Plan form (objective weights grouped) and planning runs on the left; Z, objective terms, the *% vs FIFO* callout, solver phases, Gantt charts and side-by-side comparison on the right |
| Simulation & What-if Lab | Scenario builder | Scenario A (navy edge) and B (teal edge) side by side; a run bar with replications, first seed and *Run replications*; results with the paired intervals |
| Performance Analytics | KPI comparison | Run picker grouped by strategy; bottleneck cards; replication groups; four time-series charts |
| Data & Configuration | Datasets table | Selected dataset's action bar, content counts, CSV export chips, validation report and stored assumptions; generation and manual-dataset forms in the side column |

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
  Series colours identify data, not the brand, so they did not change with the redesign. Only
  the chart frame follows the design system: a navy x-axis, light gridlines, 12–13 px labels,
  and a rounded tooltip.
- At most three series per chart, one y-axis, no dual axes. Lines are straight segments between
  buckets (`type="linear"`), because a smoothed curve would suggest values that were never
  measured.
- Gantt (Optimization Center): one lane per berth (light bar = mooring to departure, dark =
  cargo handling) and one lane per crane when the method assigns crane identities (BAP_QCAP,
  INTEGRATED). The scale is 4 px per simulated hour, with horizontal scrolling. Each bar is
  focusable and has a text description. Bar labels are 13 px, white, placed on the dark
  handling segment; the time axis is drawn as a quay rule.
- Confusion matrix (AI Congestion Prediction): a single-hue teal heatmap. Each cell's shade is
  its share of the true class (row), and the count is always printed. Text turns white only
  on cells with a share ≥ 90 %, so it keeps enough contrast.
- Interval marks (Simulation Lab results): next to each paired difference B − A, a small
  forest-plot mark shows the 95 % interval against a zero line, on a scale symmetric around 0
  for that KPI. It is navy when the interval excludes 0 and grey otherwise. It is decorative
  (`aria-hidden`): the numbers sit in the same cell.
- Digital Twin schematic: SVG labels in the condensed face at 12–14 units. A berthed vessel
  carries a single label inside its hull, shortened for narrow hulls (`VIS-0002 · 42%`); the full
  status is in the state table. Crane codes therefore no longer collide with vessel labels.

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

The tests query by role, label and visible text, never by CSS class, so restyling does not break
them. When redesigning, keep the following unchanged:

- accessible names: buttons, links, tabs, labelled fields, table captions;
- the texts the tests assert, for example *Synthetic data*, *API online*, *Run #… · dataset … · …*
  and *−20% vs FIFO*;
- `role="alert"` for errors only (`Notice` is deliberately not an alert).

The redesign was also checked in Edge at 1,440 px and 390 px on every page: no console errors,
no 5xx responses, no horizontal overflow, and the drawer opens, closes after navigating and
closes on Escape.

## Known limitations

- Training and optimisation requests are synchronous, so the page waits until the backend
  answers (bounded by the solver time limit; training time grows with the number of episodes).
- Replications are sent one after another from the browser. Closing the tab stops the
  remaining ones; finished runs stay stored.
- The configuration editor is raw JSON. The server validates it fully and reports the exact
  field path on error, but there is no per-field form.
- Times in forms are entered and shown in UTC.
- Light theme only. A dark theme would need its own steps from the same ramps and a new
  validation of the chart palette against the dark surface.
- Number fields follow the browser's language setting, so a French browser shows decimal commas
  (`0,2`).
- On phones the twin schematic scrolls sideways (minimum 720 px wide); the state table under it
  is the readable mobile view.
