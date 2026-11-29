import { useEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useSearchParams } from "react-router";
import { EmptyState, Skeleton } from "../../components/common/EmptyState";
import { Icon } from "../../components/common/Icon";
import { inputCls } from "../../components/common/ui";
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

  const runPicker = runs.data && runs.data.items.length > 0 && (
    <div className="flex min-w-0 max-w-full items-center gap-2 rounded-lg border border-line bg-panel py-1 pl-3 pr-1 shadow-panel">
      <label htmlFor="twin-run" className="flex shrink-0 items-center gap-1.5 text-xs font-semibold text-navy-800">
        <Icon name="simulation" className="h-4 w-4 text-navy-600" />
        Simulation run
      </label>
      <select
        id="twin-run"
        value={runId ?? ""}
        onChange={(e) => setRunId(Number(e.target.value))}
        className={`${inputCls} w-auto! min-w-0 max-w-[22rem] border-transparent! shadow-none! hover:border-line!`}
      >
        {runs.data.items.map((r) => (
          <option key={r.id} value={r.id}>
            #{r.id} · dataset {r.dataset_id} · {r.strategy} · seed {r.random_seed}
          </option>
        ))}
      </select>
    </div>
  );

  return (
    <>
      <PageHeader
        title="Digital Twin"
        description="Schematic 2D view of the virtual terminal, replayed from the events of a stored simulation run. Simulated time, synthetic data, no live connection to real terminal systems."
        actions={runPicker}
      />
      {runs.isPending && <Skeleton label="Loading simulation runs…" rows={6} />}
      {runs.isError && <p role="alert" className="text-sm text-danger">Simulation runs could not be loaded.</p>}
      {runs.data && runs.data.items.length === 0 && (
        <EmptyState
          icon="twin"
          title="Nothing to replay yet"
          description="The digital twin replays COMPLETED simulation runs. Run one with POST /api/v1/simulations, then come back."
        />
      )}
      {runId !== null && (
        <TwinWorkspace key={runId} runId={runId} initialTime={runId === linkedRun ? linkedTime : null} />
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
    return <Skeleton label="Building the twin state from the event log…" rows={8} />;
  }
  const state = current.state;
  const s = state.summary;
  const busy = control.isPending;
  const sliderValue = draft ?? state.time_h;
  const commitSeek = () => {
    if (draft !== null) control.mutate({ action: "seek", time_h: draft });
    setDraft(null);
  };
  const transport =
    "inline-flex h-9 items-center gap-1.5 rounded-md border border-line-strong bg-panel px-3 text-sm font-medium text-navy-900 transition-colors hover:border-navy-300 hover:bg-navy-50 disabled:opacity-50";
  const stats: [string, string][] = [
    ["Waiting vessels", String(s.queue_length)],
    ["Berths occupied", `${s.berths_occupied} / ${s.berths_total}`],
    ["Cranes working", String(s.cranes_working)],
    ["Cranes down", String(s.cranes_down)],
    ["Yard occupancy", s.yard_occupancy_ratio === null ? "n/a" : `${(100 * s.yard_occupancy_ratio).toFixed(1)}%`],
    ["Vessels departed", `${s.vessels_departed} / ${state.vessels.length}`],
    ["Moves handled", s.moves_handled.toLocaleString("en-US")],
  ];

  return (
    <div className="space-y-6">
      <Panel
        tone="primary"
        title="Terminal (schematic)"
        subtitle={`${layout.data.dataset_name}. ${layout.data.note}`}
      >
        <div className="mb-4 grid grid-cols-1 gap-4 rounded-lg border border-line bg-navy-50 p-3 lg:grid-cols-[1fr_auto] lg:items-center">
          <div className="min-w-0 space-y-3">
            <div className="flex flex-wrap items-center gap-2" role="toolbar" aria-label="Playback controls">
              <button type="button" disabled={busy} onClick={() => control.mutate({ action: "step_back" })} className={transport}>
                <Icon name="previous" className="h-4 w-4" /> Previous event
              </button>
              <button type="button" disabled={busy}
                      onClick={() => control.mutate({ action: current.playing ? "pause" : "play" })}
                      className="inline-flex h-9 min-w-24 items-center justify-center gap-1.5 rounded-md bg-accent-600 px-4 text-sm font-semibold text-white shadow-sm transition-colors hover:bg-accent-700 disabled:opacity-50">
                <Icon name={current.playing ? "pause" : "play"} className="h-4 w-4" strokeWidth={2.25} />
                {current.playing ? "Pause" : "Play"}
              </button>
              <button type="button" disabled={busy} onClick={() => control.mutate({ action: "step" })} className={transport}>
                Next event <Icon name="next" className="h-4 w-4" />
              </button>
              <label htmlFor="twin-speed" className="ml-1 text-xs font-semibold text-navy-800">Speed</label>
              <select id="twin-speed" value={current.speed}
                      onChange={(e) => control.mutate({ action: "speed", speed: Number(e.target.value) })}
                      className={`${inputCls} h-9 w-auto!`}>
                {SPEEDS.map((v) => (
                  <option key={v} value={v}>{v} sim h / s</option>
                ))}
              </select>
            </div>
            <div className="flex items-center gap-3">
              <label htmlFor="twin-time" className="sr-only">Simulated time</label>
              <input id="twin-time" type="range" min={0} max={current.end_h} step={0.25} value={sliderValue}
                     onChange={(e) => setDraft(Number(e.target.value))} onPointerUp={commitSeek} onKeyUp={commitSeek}
                     className="h-2 w-full cursor-pointer" />
              <span className="w-36 shrink-0 text-right font-mono text-xs tabular-nums text-navy-900">
                {sliderValue.toFixed(2)} / {current.end_h.toFixed(1)} h
              </span>
            </div>
          </div>
          <div className="rounded-md bg-navy-950 px-4 py-2.5 text-white lg:min-w-60">
            <p className="flex items-center gap-1.5 text-xs text-navy-300">
              <span className={`h-2 w-2 rounded-full ${current.playing ? "animate-pulse bg-accent-400" : "bg-navy-300"}`} aria-hidden="true" />
              Simulated clock
            </p>
            <p className="mt-0.5 font-mono text-xl font-semibold tabular-nums">{formatSimTime(state.sim_time)}</p>
            <p className="text-xs text-navy-200">
              t = {state.time_h.toFixed(2)} h · event {state.event_index} · {current.playing ? "playing" : "paused"}
              {state.ended ? " · end of run" : ""}
            </p>
          </div>
        </div>

        <dl className="mb-4 grid grid-cols-2 overflow-hidden rounded-md border border-line bg-line [gap:1px] sm:grid-cols-4 xl:grid-cols-7" aria-label="Terminal now">
          {stats.map(([k, v]) => (
            <div key={k} className="bg-panel px-3 py-2">
              <dt className="text-xs text-muted">{k}</dt>
              <dd className="font-display text-lg font-semibold tabular-nums text-navy-950">{v}</dd>
            </div>
          ))}
        </dl>

        <div className="relative overflow-x-auto rounded-md border border-line">
          <TerminalView layout={layout.data} state={state} />
        </div>
        <p className="mt-2 text-xs text-muted">{state.time_note}</p>
      </Panel>

      <div className="grid grid-cols-1 gap-6 xl:grid-cols-3">
        <Panel title="State details" subtitle="Text alternative of the schematic view" className="xl:col-span-2">
          <TwinStateTable state={state} />
        </Panel>
        <Panel title="Latest events">
          {state.recent_events.length === 0 ? (
            <p className="text-sm text-muted">No event yet.</p>
          ) : (
            <ol className="divide-y divide-line/70 text-sm" aria-label="Latest simulation events">
              {[...state.recent_events].reverse().map((e) => (
                <li key={e.seq} className="flex gap-3 py-1.5">
                  <span className="w-14 shrink-0 font-mono text-xs leading-5 tabular-nums text-muted">{e.time_h.toFixed(2)}</span>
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
