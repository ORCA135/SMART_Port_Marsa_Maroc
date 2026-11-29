import { useEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useSearchParams } from "react-router";
import { EmptyState } from "../../components/common/EmptyState";
import { PageHeader } from "../../components/common/PageHeader";
import { Panel } from "../../components/common/Panel";
import { TerminalView } from "../../components/maps/TerminalView";
import { TwinStateTable } from "../../components/tables/TwinStateTable";
import { useTwinSession } from "../../hooks/useTwinSession";
import { simulationService } from "../../services/simulationService";

const SPEEDS = [1, 6, 24, 72];

function formatSimTime(iso: string): string {
  return iso.slice(0, 16).replace("T", " ");
}

export function DigitalTwinPage() {
  const runs = useQuery({
    queryKey: ["simulations", "completed", 50],
    queryFn: ({ signal }) => simulationService.listRuns({ limit: 50, status: "COMPLETED" }, signal),
  });
  // deep link: /digital-twin?run=<id>&t=<simulated hours>
  const [params] = useSearchParams();
  const linkedRun = Number(params.get("run")) || null;
  const linkedTime = params.get("t") !== null ? Number(params.get("t")) : null;
  const [runId, setRunId] = useState<number | null>(null);
  useEffect(() => {
    if (runId !== null || !runs.data) return;
    const linked = runs.data.items.find((r) => r.id === linkedRun);
    if (linked) setRunId(linked.id);
    else if (runs.data.items[0]) setRunId(runs.data.items[0].id);
  }, [runs.data, runId, linkedRun]);

  return (
    <>
      <PageHeader
        title="Digital Twin"
        description="Schematic 2D view of the virtual terminal, replayed from the events of a stored simulation run. Simulated time, synthetic data, no live connection to real terminal systems."
      />
      {runs.isPending && <p role="status" className="text-sm text-muted">Loading simulation runs…</p>}
      {runs.isError && <p role="alert" className="text-sm text-danger">Simulation runs could not be loaded.</p>}
      {runs.data && runs.data.items.length === 0 && (
        <Panel title="No simulation run">
          <EmptyState
            title="Nothing to replay yet"
            description="The digital twin replays COMPLETED simulation runs. Run one with POST /api/v1/simulations, then come back."
          />
        </Panel>
      )}
      {runs.data && runs.data.items.length > 0 && (
        <>
          <div className="mb-4 flex flex-wrap items-center gap-3">
            <label htmlFor="twin-run" className="text-sm font-medium text-ink">
              Simulation run
            </label>
            <select
              id="twin-run"
              value={runId ?? ""}
              onChange={(e) => setRunId(Number(e.target.value))}
              className="rounded-md border border-line bg-panel px-2 py-1 text-sm"
            >
              {runs.data.items.map((r) => (
                <option key={r.id} value={r.id}>
                  #{r.id} · dataset {r.dataset_id} · {r.strategy} · seed {r.random_seed}
                </option>
              ))}
            </select>
          </div>
          {runId !== null && (
            <TwinWorkspace key={runId} runId={runId} initialTime={runId === linkedRun ? linkedTime : null} />
          )}
        </>
      )}
    </>
  );
}

function TwinWorkspace({ runId, initialTime }: { runId: number; initialTime: number | null }) {
  const { layout, session, current, control } = useTwinSession(runId);
  const [draft, setDraft] = useState<number | null>(null);
  const seeded = useRef(false);
  useEffect(() => {
    if (!seeded.current && session.data && initialTime !== null && Number.isFinite(initialTime)) {
      seeded.current = true;
      control.mutate({ action: "seek", time_h: Math.max(0, initialTime) });
    }
  }, [session.data, initialTime, control]);

  if (layout.isError || session.isError) {
    return <p role="alert" className="text-sm text-danger">The twin could not be loaded for this run.</p>;
  }
  if (!layout.data || !current) {
    return <p role="status" className="text-sm text-muted">Building the twin state from the event log…</p>;
  }
  const state = current.state;
  const s = state.summary;
  const busy = control.isPending;
  const sliderValue = draft ?? state.time_h;
  const commitSeek = () => {
    if (draft !== null) control.mutate({ action: "seek", time_h: draft });
    setDraft(null);
  };

  return (
    <div className="grid gap-6 xl:grid-cols-4">
      <div className="space-y-4 xl:col-span-3">
        <Panel
          title="Terminal (schematic)"
          subtitle={`${layout.data.dataset_name}. ${layout.data.note}`}
        >
          <div className="mb-3 flex flex-wrap items-center gap-2" role="toolbar" aria-label="Playback controls">
            <button type="button" disabled={busy} onClick={() => control.mutate({ action: "step_back" })}
                    className="rounded-md border border-line px-2.5 py-1 text-sm hover:bg-surface disabled:opacity-50">
              ◀ Previous event
            </button>
            <button type="button" disabled={busy}
                    onClick={() => control.mutate({ action: current.playing ? "pause" : "play" })}
                    className="rounded-md bg-navy-800 px-3 py-1 text-sm font-medium text-white hover:bg-navy-700 disabled:opacity-50">
              {current.playing ? "Pause" : "Play"}
            </button>
            <button type="button" disabled={busy} onClick={() => control.mutate({ action: "step" })}
                    className="rounded-md border border-line px-2.5 py-1 text-sm hover:bg-surface disabled:opacity-50">
              Next event ▶
            </button>
            <label htmlFor="twin-speed" className="ml-2 text-xs text-muted">Speed</label>
            <select id="twin-speed" value={current.speed}
                    onChange={(e) => control.mutate({ action: "speed", speed: Number(e.target.value) })}
                    className="rounded-md border border-line bg-panel px-2 py-1 text-sm">
              {SPEEDS.map((v) => (
                <option key={v} value={v}>{v} sim h / s</option>
              ))}
            </select>
          </div>
          <div className="mb-4 flex items-center gap-3">
            <label htmlFor="twin-time" className="sr-only">Simulated time</label>
            <input id="twin-time" type="range" min={0} max={current.end_h} step={0.25} value={sliderValue}
                   onChange={(e) => setDraft(Number(e.target.value))} onPointerUp={commitSeek} onKeyUp={commitSeek}
                   className="w-full accent-[var(--color-accent-600)]" />
            <span className="w-40 shrink-0 text-right font-mono text-xs tabular-nums text-ink">
              {sliderValue.toFixed(2)} / {current.end_h.toFixed(1)} h
            </span>
          </div>
          <TerminalView layout={layout.data} state={state} />
        </Panel>
        <Panel title="State details" subtitle="Text alternative of the schematic view">
          <TwinStateTable state={state} />
        </Panel>
      </div>

      <div className="space-y-4">
        <Panel title="Simulated clock">
          <p className="font-mono text-lg font-semibold tabular-nums text-ink">{formatSimTime(state.sim_time)}</p>
          <p className="mt-1 text-xs text-muted">
            t = {state.time_h.toFixed(2)} h · event {state.event_index} · {current.playing ? "playing" : "paused"}
            {state.ended ? " · end of run" : ""}
          </p>
          <p className="mt-2 text-xs text-muted">{state.time_note}</p>
        </Panel>
        <Panel title="Terminal now">
          <dl className="grid grid-cols-2 gap-x-3 gap-y-2 text-sm">
            <dt className="text-muted">Waiting vessels</dt><dd className="text-right tabular-nums">{s.queue_length}</dd>
            <dt className="text-muted">Berths occupied</dt><dd className="text-right tabular-nums">{s.berths_occupied} / {s.berths_total}</dd>
            <dt className="text-muted">Cranes working</dt><dd className="text-right tabular-nums">{s.cranes_working}</dd>
            <dt className="text-muted">Cranes down</dt><dd className="text-right tabular-nums">{s.cranes_down}</dd>
            <dt className="text-muted">Yard occupancy</dt>
            <dd className="text-right tabular-nums">{s.yard_occupancy_ratio === null ? "n/a" : `${(100 * s.yard_occupancy_ratio).toFixed(1)}%`}</dd>
            <dt className="text-muted">Vessels departed</dt><dd className="text-right tabular-nums">{s.vessels_departed} / {state.vessels.length}</dd>
            <dt className="text-muted">Moves handled</dt><dd className="text-right tabular-nums">{s.moves_handled.toLocaleString("en-US")}</dd>
          </dl>
        </Panel>
        <Panel title="Latest events">
          {state.recent_events.length === 0 ? (
            <p className="text-sm text-muted">No event yet.</p>
          ) : (
            <ol className="space-y-1 text-xs" aria-label="Latest simulation events">
              {[...state.recent_events].reverse().map((e) => (
                <li key={e.seq} className="flex gap-2">
                  <span className="w-12 shrink-0 font-mono tabular-nums text-muted">{e.time_h.toFixed(2)}</span>
                  <span className="text-ink">
                    {e.event_type.replaceAll("_", " ").toLowerCase()} {e.visit_code ?? e.crane_code ?? e.berth_code ?? ""}
                    {e.quantity ? ` (${e.quantity})` : ""}
                  </span>
                </li>
              ))}
            </ol>
          )}
        </Panel>
      </div>
    </div>
  );
}
