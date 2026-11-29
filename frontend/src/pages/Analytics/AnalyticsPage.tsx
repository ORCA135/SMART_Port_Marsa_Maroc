import { useQueries, useQuery } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { TimeChart } from "../../components/charts/charts";
import { DatasetPicker, useCurrentDataset } from "../../components/common/DatasetPicker";
import { PageHeader } from "../../components/common/PageHeader";
import { Panel } from "../../components/common/Panel";
import { StatusPill } from "../../components/common/StatusPill";
import { ErrorBanner, btn, inputCls, utc } from "../../components/common/ui";
import { deriveAlerts } from "../../lib/alerts";
import { fmt, summarize } from "../../lib/stats";
import { simulationApi } from "../../services/resources";
import type { SimulationRunDetail } from "../../types/simulation";

export const COMPARE_KPIS = [
  "avg_waiting_time_h", "max_waiting_time_h", "avg_turnaround_time_h", "berth_occupancy_rate_pct",
  "crane_utilization_pct", "yard_occupancy_avg_pct", "yard_occupancy_peak_pct", "yard_blocking_time_h",
  "avg_queue_length", "congestion_duration_h", "throughput_moves", "vessels_completed",
];  // prettier-ignore

/** Runs that differ only by seed share a group key (same dataset, strategy and configuration). */
export function groupKey(run: SimulationRunDetail): string {
  const { seed: _seed, ...rest } = run.configuration as Record<string, unknown>;
  return `${run.dataset_id}|${run.strategy}|${JSON.stringify(rest)}`;
}

/** "avg_waiting_time_h" -> "avg waiting time" (the unit is shown separately). */
export function kpiLabel(metric: string): string {
  return metric.replace(/_(h|pct)$/, "").replaceAll("_", " ");
}

/** Configuration keys whose values differ between groups (what distinguishes the scenarios). */
export function distinguishingKeys(configs: Record<string, unknown>[]): string[] {
  const keys = new Set(configs.flatMap((c) => Object.keys(c)));
  // "plan" (OPTIMIZED) is identified by its short "plan_source"; listing the plan itself is unreadable
  return [...keys].filter((k) => k !== "seed" && k !== "plan" && new Set(configs.map((c) => JSON.stringify(c[k] ?? null))).size > 1).sort();
}

export function toCsv(rows: (string | number | null)[][]): string {
  const cell = (v: string | number | null) => {
    const s = v === null ? "" : String(v);
    return /[",\n]/.test(s) ? `"${s.replaceAll('"', '""')}"` : s;
  };
  return rows.map((r) => r.map(cell).join(",")).join("\n");
}

function download(name: string, text: string) {
  const url = URL.createObjectURL(new Blob([text], { type: "text/csv" }));
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
  URL.revokeObjectURL(url);
}

export function AnalyticsPage() {
  const dataset = useCurrentDataset();
  return (
    <>
      <PageHeader
        title="Performance Analytics"
        description="Compare stored simulation runs, group replications into confidence intervals, inspect KPI time series and export the results. All values come from stored runs."
        actions={<DatasetPicker />}
      />
      {dataset ? <Analytics key={dataset.id} datasetId={dataset.id} /> : (
        <Panel title="No dataset selected"><p className="text-sm text-muted">Generate a dataset first.</p></Panel>
      )}
    </>
  );
}

function Analytics({ datasetId }: { datasetId: number }) {
  const runs = useQuery({
    queryKey: ["simulations", datasetId, "completed"],
    queryFn: ({ signal }) => simulationApi.list({ dataset_id: datasetId, status: "COMPLETED", limit: 100, sort: "-id" }, signal),
  });
  const [chosen, setChosen] = useState<number[]>([]);
  const ids = chosen.length ? chosen : (runs.data?.items.slice(0, 5).map((r) => r.id) ?? []);
  const details = useQueries({
    queries: ids.map((id) => ({ queryKey: ["simulation", id], queryFn: ({ signal }: { signal: AbortSignal }) => simulationApi.get(id, signal) })),
  });
  const loaded = details.map((d) => d.data).filter((d): d is SimulationRunDetail => !!d);
  const toggle = (id: number) => setChosen((c) => {
    const base = c.length ? c : ids;
    return base.includes(id) ? base.filter((x) => x !== id) : [...base, id];
  });  // prettier-ignore

  if (runs.isPending) return <p role="status" className="text-sm text-muted">Loading runs…</p>;
  if (runs.isError) return <ErrorBanner error={runs.error} />;
  if (runs.data.items.length === 0) {
    return <Panel title="No completed run"><p className="text-sm text-muted">Run simulations in the Simulation &amp; What-if Lab first.</p></Panel>;
  }
  return (
    <div className="space-y-6">
      <Panel title="Runs" subtitle="Tick the runs to compare (default: the 5 most recent)">
        <ul className="flex flex-wrap gap-2">
          {runs.data.items.map((r) => (
            <li key={r.id}>
              <label className={`flex cursor-pointer items-center gap-1.5 rounded-md border px-2 py-1 text-xs ${ids.includes(r.id) ? "border-accent-500 bg-accent-50" : "border-line"}`}>
                <input type="checkbox" checked={ids.includes(r.id)} onChange={() => toggle(r.id)} />
                #{r.id} {r.strategy} seed {r.random_seed}
              </label>
            </li>
          ))}
        </ul>
      </Panel>
      {loaded.length > 0 && <Comparison runs={loaded} />}
      {loaded.length > 0 && <GroupedIntervals runs={loaded} />}
      {loaded.length > 0 && <TimeseriesPanel runs={loaded} />}
    </div>
  );  // prettier-ignore
}

function Comparison({ runs }: { runs: SimulationRunDetail[] }) {
  const value = (r: SimulationRunDetail, m: string) => r.kpis.find((k) => k.metric === m)?.value ?? null;
  const unit = (m: string) => runs[0]?.kpis.find((k) => k.metric === m)?.unit ?? "";
  const exportCsv = () => download("kpi_comparison.csv", toCsv([
    ["metric", "unit", ...runs.map((r) => `run_${r.id}`)],
    ...COMPARE_KPIS.map((m) => [m, unit(m), ...runs.map((r) => value(r, m))]),
  ]));  // prettier-ignore
  return (
    <Panel title="KPI comparison" subtitle="One column per run; synthetic results"
           actions={<button type="button" className={btn.secondary} onClick={exportCsv}>Export CSV</button>}>
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <caption className="sr-only">KPI comparison</caption>
          <thead><tr className="border-b border-line text-left text-xs text-muted"><th scope="col" className="pb-2">KPI</th>
            {runs.map((r) => <th key={r.id} scope="col" className="pb-2 text-right">#{r.id} {r.strategy}<br /><span className="font-normal">seed {r.random_seed}</span></th>)}</tr></thead>
          <tbody>{COMPARE_KPIS.map((m) => (
            <tr key={m} className="border-b border-line/60"><th scope="row" className="py-1 text-left font-normal">{kpiLabel(m)} <span className="text-muted">({unit(m)})</span></th>
              {runs.map((r) => <td key={r.id} className="text-right tabular-nums">{fmt(value(r, m), 2)}</td>)}</tr>
          ))}</tbody>
        </table>
      </div>
      <div className="mt-4 grid gap-3 md:grid-cols-2">
        {runs.slice(0, 4).map((r) => {
          const alerts = deriveAlerts(r.kpis);
          return (
            <div key={r.id} className="rounded-md border border-line p-3">
              <p className="mb-1 text-xs font-semibold">Bottlenecks in run #{r.id}</p>
              {alerts.length === 0 ? <p className="text-xs text-muted">No rule triggered.</p> : (
                <ul className="space-y-1">{alerts.map((a) => (
                  <li key={a.id} className="text-xs"><StatusPill tone={a.level} label={a.title} /> <span className="text-ink">{a.explanation}</span></li>
                ))}</ul>
              )}
            </div>
          );
        })}
      </div>
    </Panel>
  );  // prettier-ignore
}

function GroupedIntervals({ runs }: { runs: SimulationRunDetail[] }) {
  const groups = useMemo(() => {
    const g = new Map<string, SimulationRunDetail[]>();
    for (const r of runs) g.set(groupKey(r), [...(g.get(groupKey(r)) ?? []), r]);
    return [...g.values()];
  }, [runs]);
  const metrics = ["avg_waiting_time_h", "avg_turnaround_time_h", "berth_occupancy_rate_pct", "throughput_moves"];
  const diff = distinguishingKeys(groups.map((g) => g[0]!.configuration as Record<string, unknown>));
  const describe = (r: SimulationRunDetail) => {
    const cfg = r.configuration as Record<string, unknown>;
    return [r.strategy, ...diff.map((k) => `${k} = ${JSON.stringify(cfg[k] ?? null)}`)].join(" · ");
  };
  return (
    <Panel title="Replication groups" subtitle="Runs with identical dataset, strategy and parameters (seed excepted) are pooled: mean [95% t-interval]">
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <caption className="sr-only">Replication groups</caption>
          <thead><tr className="border-b border-line text-left text-xs text-muted"><th scope="col" className="pb-2">Group</th><th scope="col" className="pb-2 text-right">n</th>
            {metrics.map((m) => <th key={m} scope="col" className="pb-2 text-right">{kpiLabel(m)} ({m.endsWith("_h") ? "h" : m.endsWith("_pct") ? "%" : "moves"})</th>)}</tr></thead>
          <tbody>{groups.map((g) => (
            <tr key={g[0]!.id} className="border-b border-line/60">
              <th scope="row" className="py-1 text-left font-normal">{describe(g[0]!)}<br /><span className="text-xs text-muted">runs {g.map((r) => `#${r.id}`).join(", ")}</span></th>
              <td className="text-right tabular-nums">{g.length}</td>
              {metrics.map((m) => {
                const s = summarize(g.map((r) => r.kpis.find((k) => k.metric === m)?.value ?? Number.NaN));
                return <td key={m} className="text-right tabular-nums">{s ? (s.low === null ? fmt(s.mean, 2) : `${fmt(s.mean, 2)} [${fmt(s.low, 2)}, ${fmt(s.high, 2)}]`) : "—"}</td>;
              })}
            </tr>
          ))}</tbody>
        </table>
      </div>
      <p className="mt-2 text-xs text-muted">A group of one run has no interval. Replicate a scenario in the Simulation Lab to obtain one.</p>
    </Panel>
  );  // prettier-ignore
}

function TimeseriesPanel({ runs }: { runs: SimulationRunDetail[] }) {
  const [runId, setRunId] = useState(runs[0]!.id);
  const [bucket, setBucket] = useState(24);
  const id = runs.some((r) => r.id === runId) ? runId : runs[0]!.id;
  const ts = useQuery({ queryKey: ["timeseries", id, bucket], queryFn: ({ signal }) => simulationApi.timeseries(id, bucket, signal) });
  const rows = (ts.data?.rows ?? []).map((r) => ({
    ...r, t: r.end_h,
    yard_pct: ts.data!.yard_capacity ? (100 * r.yard_occupancy_end) / ts.data!.yard_capacity : null,
  }));  // prettier-ignore
  return (
    <Panel title="Time series" subtitle={ts.data?.note ?? "Per-bucket aggregates recomputed from the stored event log"}
           actions={
             <div className="flex gap-2">
               <label className="sr-only" htmlFor="ts-run">Run</label>
               <select id="ts-run" className={`${inputCls} w-28`} value={id} onChange={(e) => setRunId(Number(e.target.value))}>
                 {runs.map((r) => <option key={r.id} value={r.id}>Run #{r.id}</option>)}
               </select>
               <label className="sr-only" htmlFor="ts-bucket">Bucket size (simulated hours)</label>
               <select id="ts-bucket" className={`${inputCls} w-24`} value={bucket} onChange={(e) => setBucket(Number(e.target.value))}>
                 {[6, 12, 24, 48].map((b) => <option key={b} value={b}>{b} h</option>)}
               </select>
               {ts.data && <button type="button" className={btn.secondary} onClick={() => download(`run_${id}_timeseries.csv`, toCsv([
                 Object.keys(ts.data.rows[0] ?? {}), ...ts.data.rows.map((r) => Object.values(r) as (number | null)[])]))}>CSV</button>}
             </div>
           }>
      {ts.isError && <ErrorBanner error={ts.error} />}
      {ts.isPending ? <p role="status" className="text-sm text-muted">Loading…</p> : (
        <div className="grid gap-6 lg:grid-cols-2">
          <TimeChart title="Moves handled per bucket" data={rows} xKey="t" xLabel="Simulated hour" unit="moves" series={[{ key: "moves", label: "Moves" }]} />
          <TimeChart title="Queue and berth use (time-weighted means)" data={rows} xKey="t" xLabel="Simulated hour" unit="count"
                     series={[{ key: "avg_queue", label: "Vessels waiting" }, { key: "avg_berths_occupied", label: "Berths occupied" }, { key: "avg_cranes_down", label: "Cranes down" }]} />
          <TimeChart title="Yard occupancy at bucket end" data={rows} xKey="t" xLabel="Simulated hour" unit="%" series={[{ key: "yard_pct", label: "Yard occupancy" }]} />
          <TimeChart title="Arrivals and departures per bucket" data={rows} xKey="t" xLabel="Simulated hour" unit="vessels"
                     series={[{ key: "arrivals", label: "Arrivals" }, { key: "departures", label: "Departures" }]} />
        </div>
      )}
      {runs.find((r) => r.id === id) && <p className="mt-2 text-xs text-muted">Run #{id} finished {utc(runs.find((r) => r.id === id)!.finished_at)}</p>}
    </Panel>
  );  // prettier-ignore
}
