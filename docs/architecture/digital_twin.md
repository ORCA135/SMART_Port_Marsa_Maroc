# Digital Twin (Milestone 6)

Code: `intelligence/digital_twin/` (framework-independent) · API: `/api/v1/digital-twin` ·
UI: *Digital Twin* page · Version: `digital-twin/1.0.0`.

> The twin is an **experimental virtual model** driven by the events of stored *simulation*
> runs. It is **not** connected to live Port of Casablanca / Marsa Maroc systems. Every time
> shown is **simulated time** (hours from the dataset epoch), never wall-clock time.

## Architecture

```
simulation_events (DB) ──► TwinReplayer ──► TwinState at time t ──► API (JSON) ──► React SVG view
   (seq-ordered)          strict state machines   (pure data)                    (presentational only)
                          + checkpoints
PlaybackManager: play / pause / step / seek / speed  →  maps real seconds to simulated hours
```

* **State** (`state/model.py`): vessels (phase, berth, cranes, moves done, yard blocking and
  export waits), berths (occupant, closed), cranes (IDLE / WORKING / DOWN + kind), aggregate
  yard (occupancy, flows), waiting queue (order of joining) and counters.
* **Transitions** (`events/apply.py`): one function applies one simulation event. The state
  machines are explicit:

| Entity | Allowed transitions |
|--------|---------------------|
| Vessel | EXPECTED →(arrival) ARRIVED →(wait) WAITING →(berth allocated) BERTHING →(moored) MOORED →(first batch) HANDLING →(handling complete) UNBERTHING →(departure) DEPARTED. ARRIVED → BERTHING when a berth is free; MOORED → UNBERTHING for a call with 0 moves. |
| Crane | IDLE ⇄ WORKING (assigned / released); IDLE ⇄ DOWN (maintenance or failure). A working crane is always released before going down. |
| Berth | free ⇄ occupied (berthing start / departure); `closed` is an independent flag (a closure may begin while occupied, which the simulator logs as an overrun). |
| Time | never decreases. |

In **strict mode** (always used for simulation events), any violation raises `TransitionError`,
so the twin cannot silently diverge from the event stream. A replay of an event log that no
longer matches its dataset (e.g. the dataset was edited after the run) is refused with HTTP 409.

* **Invariants** (`check_invariants`): berth occupant ⇔ vessel berth; working crane ⇔ the
  vessel's crane list; queue = set of WAITING vessels, without duplicates; yard occupancy ≥ 0
  and ≤ capacity (unless overflow is allowed); arrival and departure counters match the
  vessel phases.
* **Synchronisation** (`synchronization/replayer.py`): events are applied in sequence order,
  with deep-copied checkpoints every 250 events. `state_at(t)` includes every event with
  time ≤ t, built from the nearest checkpoint. It also supports next and previous event
  times. A 30-visit run (~1,300 events) builds in ~3 ms, and `state_at` takes < 1 ms.
* **Playback** (`synchronization/playback.py`): `sim_time = cursor + (clock − anchor) × speed`
  while playing (speed in simulated hours per real second, ≤ 720), clamped to the run's end,
  where playback stops automatically. The clock is injectable for deterministic tests.

## API

| Endpoint | Purpose |
|----------|---------|
| `GET /digital-twin/layout?run_id=` | Static schematic: berths (chainage, length), cranes, yard capacity and zones |
| `GET /digital-twin/state?run_id=&time_h=` | Historical state at a simulated time (default: end of run = final state) |
| `GET /digital-twin/timeline?run_id=` | Markers for the time slider (arrivals, departures, crane down/up, closures, yard blocking) |
| `POST /digital-twin/sessions` | Playback session (paused at t=0) |
| `GET /digital-twin/sessions/{id}` | **Current** state at the session's simulated time |
| `POST /digital-twin/sessions/{id}/control` | `play`, `pause`, `step`, `step_back`, `seek` (`time_h`), `speed` (`speed`) |
| `DELETE /digital-twin/sessions/{id}` | End a session |

Replayers are cached per application instance (LRU, 8 runs). A cached entry is reused only if
the run still exists with the same finish time, so a deleted run, or a new run that reused its
id, is never served stale. Sessions are held in memory per instance (bounded, oldest evicted).

## 2D view

`TerminalView` is a pure SVG component that receives a layout and a state. Geometry is computed
by the pure function `terminalGeometry` (unit-tested):

* Quay drawn to scale (berth chainage and length from the dataset); vessels at berth to scale
  (length), with a bar showing moves done; status written inside the hull (e.g.
  `HANDLING 85%`, `BLOCKED: yard full`, `MOORED: no crane`).
* Anchorage band with the queue in order of joining (priority label per vessel).
* Cranes drawn over the vessel they work on. Idle and down cranes are shown in a separate
  strip; DOWN is labelled in text, not colour only.
* Yard drawn as one **aggregate** bar, because the simulation does not split occupancy per
  zone. Zone boundaries are reference marks only; no per-zone occupancy is invented.
* Accessibility: `role="img"` with a generated text description, plus a table alternative
  (berths, cranes, queue) under the view.
* Controls: previous/next event, play/pause, speed, time slider (seek). Deep links:
  `/digital-twin?run=<id>&t=<hours>`.

## Verification

| Test | Result |
|------|--------|
| Hand-checked states at key moments of a deterministic two-vessel run | pass |
| Invariants after every prefix of that run | pass |
| 8 crafted invalid event sequences (departure before arrival, double berthing, assigning a DOWN crane, a working crane going down, time going backwards, unknown visit, …) | all rejected |
| Strict replay with invariants after **every event**: 3 profiles × 3 seeds, extra stochastic failures (MTBF 60 h) | 0 violations; end state = simulation result (phases, berth and times per vessel, moves, final yard) |
| Development check: 12 runs, 18,731 events | 0 violations |
| Checkpoint seek vs linear replay at 17 random times | identical states |
| Playback with a fake clock (play, pause freeze, speed change, end clamping, step, bounds) | pass |
| API on SQLite and PostgreSQL (layout, states vs stored events, timeline, sessions) | pass |
| UI (render, controls, deep link, empty state) | pass |

## Limitations

* The twin replays **past simulation runs**. There is no live data feed, and the state is not
  synchronised with any external system.
* The yard is aggregate (see above). Crane positions along the rail are schematic: there is no
  travel time and no non-crossing.
* Sessions and caches are in memory: lost on restart, not shared between server processes.
