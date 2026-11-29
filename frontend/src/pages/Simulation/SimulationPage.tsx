import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useSearchParams } from "react-router";
import { DatasetPicker, useCurrentDataset } from "../../components/common/DatasetPicker";
import { PageHeader } from "../../components/common/PageHeader";
import { Panel } from "../../components/common/Panel";
import { StatusPill } from "../../components/common/StatusPill";
import { ErrorBanner, Field, NumberInput, btn, inputCls } from "../../components/common/ui";
import { fmt, pairedDifference, summarize, type Summary } from "../../lib/stats";
import { optimizationApi, simulationApi } from "../../services/resources";
import type { SimulationRunDetail } from "../../types/simulation";

export interface ScenarioParams {
  strategy: "FIFO" | "PRIORITY" | "OPTIMIZED";
  optimization_run_id: number | "";
  productivity_multiplier: number | "";
  failure_mtbf_h: number | "";
  initial_backlog_ratio: number | "";
  arrival_mode: "actual" | "scheduled" | "scheduled_with_noise";
  allow_yard_overflow: boolean;
}

const BASE_PARAMS: ScenarioParams = {
  strategy: "FIFO", optimization_run_id: "", productivity_multiplier: "", failure_mtbf_h: "", initial_backlog_ratio: "",
  arrival_mode: "actual", allow_yard_overflow: false,
};  // prettier-ignore

/** Presets change simulation parameters only (the dataset stays untouched). */
export const PRESETS: Record<string, { label: string; params: Partial<ScenarioParams> }> = {
  baseline: { label: "Baseline (dataset settings)", params: {} },
  priority: { label: "Priority-based berth queue", params: { strategy: "PRIORITY" } },
  productivity: { label: "Reduced crane productivity (-20%)", params: { productivity_multiplier: 0.8 } },
  failures: { label: "Frequent crane failures (MTBF 50 h)", params: { failure_mtbf_h: 50 } },
  yard: { label: "Yard pressure (90% initial backlog)", params: { initial_backlog_ratio: 0.9 } },
  noise: { label: "Unreliable arrivals (ETA + noise)", params: { arrival_mode: "scheduled_with_noise" } },
};

export const LAB_KPIS: { metric: string; label: string; unit: string }[] = [
  { metric: "avg_waiting_time_h", label: "Average waiting", unit: "h" },
  { metric: "avg_turnaround_time_h", label: "Average turnaround", unit: "h" },
  { metric: "berth_occupancy_rate_pct", label: "Berth occupancy", unit: "%" },
  { metric: "crane_utilization_pct", label: "Crane utilization", unit: "%" },
  { metric: "yard_occupancy_avg_pct", label: "Yard occupancy (avg)", unit: "%" },
  { metric: "yard_blocking_time_h", label: "Yard blocking", unit: "h" },
  { metric: "congestion_duration_h", label: "Congestion duration", unit: "h" },
  { metric: "throughput_moves", label: "Throughput", unit: "moves" },
];

export function toRequest(datasetId: number, p: ScenarioParams, seed: number) {
  const parameters: Record<string, unknown> = { arrival_mode: p.arrival_mode };
  if (p.productivity_multiplier !== "") parameters.productivity_multiplier = p.productivity_multiplier;
  if (p.failure_mtbf_h !== "") parameters.failure_mtbf_h = p.failure_mtbf_h;
  if (p.initial_backlog_ratio !== "") parameters.initial_backlog_ratio = p.initial_backlog_ratio;
  if (p.allow_yard_overflow) parameters.allow_yard_overflow = true;
  const plan = p.strategy === "OPTIMIZED" ? { optimization_run_id: p.optimization_run_id } : {};
  return { dataset_id: datasetId, strategy: p.strategy, seed, parameters, ...plan };
}

export function kpiValue(run: SimulationRunDetail, metric: string): number {
  const v = run.kpis.find((k) => k.metric === metric)?.value;
  return v === null || v === undefined ? Number.NaN : v;
}

export function SimulationPage() {
  const dataset = useCurrentDataset();
  return (
    <>
      <PageHeader
        title="Simulation & What-if Lab"
        description="Run the SimPy terminal model with replications. Scenario B, when enabled, uses the same seeds as A (common random numbers), so differences are assessed with paired 95% confidence intervals."
        actions={<DatasetPicker />}
      />
      {dataset ? <Lab key={dataset.id} datasetId={dataset.id} /> : (
        <Panel title="No dataset selected"><p className="text-sm text-muted">Generate a dataset first.</p></Panel>
      )}
    </>
  );
}

function ScenarioEditor({ id, title, value, onChange, datasetId }: {
  id: string; title: string; value: ScenarioParams; onChange: (p: ScenarioParams) => void; datasetId: number;
}) {  // prettier-ignore
  const set = <K extends keyof ScenarioParams>(k: K, v: ScenarioParams[K]) => onChange({ ...value, [k]: v });
  const plans = useQuery({
    queryKey: ["optimizations", datasetId, "with-plan"],
    queryFn: ({ signal }) => optimizationApi.list({ dataset_id: datasetId, limit: 50, sort: "-id" }, signal),
    enabled: value.strategy === "OPTIMIZED",
  });
  const usable = (plans.data?.items ?? []).filter((r) => r.objective_value !== null);
  return (
    <fieldset className="space-y-2 rounded-md border border-line p-3">
      <legend className="px-1 text-xs font-semibold text-ink">{title}</legend>
      <Field label="Preset" htmlFor={`${id}-preset`}>
        <select id={`${id}-preset`} className={inputCls} defaultValue=""
                onChange={(e) => e.target.value && onChange({ ...BASE_PARAMS, ...PRESETS[e.target.value]!.params })}>
          <option value="">Choose a preset…</option>
          {Object.entries(PRESETS).map(([k, p]) => <option key={k} value={k}>{p.label}</option>)}
        </select>
      </Field>
      <div className="grid grid-cols-2 gap-2">
        <Field label="Berth strategy" htmlFor={`${id}-strategy`}>
          <select id={`${id}-strategy`} className={inputCls} value={value.strategy} onChange={(e) => set("strategy", e.target.value as ScenarioParams["strategy"])}>
            <option value="FIFO">FIFO</option><option value="PRIORITY">PRIORITY</option>
            <option value="OPTIMIZED">OPTIMIZED (follow a stored plan)</option>
          </select>
        </Field>
        {value.strategy === "OPTIMIZED" && (
          <Field label="Plan (optimization run)" htmlFor={`${id}-plan`} hint="berth, order and crane count are followed; times shift with disturbances">
            <select id={`${id}-plan`} className={inputCls} value={value.optimization_run_id}
                    onChange={(e) => set("optimization_run_id", e.target.value === "" ? "" : Number(e.target.value))}>
              <option value="">{plans.isPending ? "Loading…" : usable.length ? "Choose a plan…" : "No plan yet: run the Optimization Center"}</option>
              {usable.map((r) => <option key={r.id} value={r.id}>#{r.id} {r.method} · {r.solver_status} · Z {r.objective_value?.toFixed(1)} h</option>)}
            </select>
          </Field>
        )}
        <Field label="Arrivals" htmlFor={`${id}-arrivals`}>
          <select id={`${id}-arrivals`} className={inputCls} value={value.arrival_mode} onChange={(e) => set("arrival_mode", e.target.value as ScenarioParams["arrival_mode"])}>
            <option value="actual">actual (ATA)</option><option value="scheduled">scheduled (ETA)</option><option value="scheduled_with_noise">ETA + noise</option>
          </select>
        </Field>
        <Field label="Productivity ×" htmlFor={`${id}-prod`} hint="empty = dataset value">
          <NumberInput id={`${id}-prod`} value={value.productivity_multiplier} min={0.1} max={2} onChange={(v) => set("productivity_multiplier", v)} />
        </Field>
        <Field label="Failure MTBF (h)" htmlFor={`${id}-mtbf`} hint="empty = no extra failures">
          <NumberInput id={`${id}-mtbf`} value={value.failure_mtbf_h} min={1} onChange={(v) => set("failure_mtbf_h", v)} />
        </Field>
        <Field label="Initial yard backlog" htmlFor={`${id}-backlog`} hint="share of capacity, 0–1">
          <NumberInput id={`${id}-backlog`} value={value.initial_backlog_ratio} min={0} max={1} onChange={(v) => set("initial_backlog_ratio", v)} />
        </Field>
        <label className="mt-5 flex items-center gap-2 text-xs text-ink">
          <input type="checkbox" checked={value.allow_yard_overflow} onChange={(e) => set("allow_yard_overflow", e.target.checked)} />
          Allow yard overflow
        </label>
      </div>
    </fieldset>
  );  // prettier-ignore
}

function Lab({ datasetId }: { datasetId: number }) {
  const client = useQueryClient();
  const [search] = useSearchParams();
  const planParam = Number(search.get("plan")) || null; // deep link from the Optimization Center
  const [a, setA] = useState<ScenarioParams>(BASE_PARAMS);
  const [b, setB] = useState<ScenarioParams>(
    planParam
      ? { ...BASE_PARAMS, strategy: "OPTIMIZED", optimization_run_id: planParam }
      : { ...BASE_PARAMS, ...PRESETS.failures!.params },
  );
  const [useB, setUseB] = useState(true);
  const [reps, setReps] = useState<number | "">(5);
  const [seed, setSeed] = useState<number | "">(100);
  const [progress, setProgress] = useState<{ done: number; total: number } | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [results, setResults] = useState<{ a: SimulationRunDetail[]; b: SimulationRunDetail[] } | null>(null);

  const missingPlan = [a, ...(useB ? [b] : [])].some((s) => s.strategy === "OPTIMIZED" && s.optimization_run_id === "");

  const run = async () => {
    const n = Math.max(1, Math.min(30, Number(reps) || 1));
    const base = Number(seed) || 0;
    const total = n * (useB ? 2 : 1);
    setError(null); setResults(null); setProgress({ done: 0, total });  // prettier-ignore
    const outA: SimulationRunDetail[] = [];
    const outB: SimulationRunDetail[] = [];
    try {
      for (let i = 0; i < n; i++) {
        outA.push(await simulationApi.run(toRequest(datasetId, a, base + i)));
        setProgress({ done: outA.length + outB.length, total });
        if (useB) {
          outB.push(await simulationApi.run(toRequest(datasetId, b, base + i)));
          setProgress({ done: outA.length + outB.length, total });
        }
      }
      setResults({ a: outA, b: outB });
    } catch (e) {
      setError(e);
      if (outA.length) setResults({ a: outA, b: outB.slice(0, outA.length) });
    } finally {
      setProgress(null);
      void client.invalidateQueries({ queryKey: ["simulations"] });
    }
  };

  return (
    <div className="space-y-6">
      <Panel title="Scenario builder" subtitle="Each replication is a full, verified simulation run stored in the database.">
        <div className="grid gap-4 lg:grid-cols-2">
          <ScenarioEditor id="a" title="Scenario A" value={a} onChange={setA} datasetId={datasetId} />
          <div>
            <label className="mb-2 flex items-center gap-2 text-sm text-ink">
              <input type="checkbox" checked={useB} onChange={(e) => setUseB(e.target.checked)} /> Compare with scenario B
            </label>
            {useB && <ScenarioEditor id="b" title="Scenario B" value={b} onChange={setB} datasetId={datasetId} />}
          </div>
        </div>
        <div className="mt-4 flex flex-wrap items-end gap-3">
          <Field label="Replications" htmlFor="lab-reps" hint="1–30 per scenario"><NumberInput id="lab-reps" value={reps} min={1} max={30} step="1" onChange={setReps} /></Field>
          <Field label="First seed" htmlFor="lab-seed" hint="seeds first … first + n − 1"><NumberInput id="lab-seed" value={seed} min={0} step="1" onChange={setSeed} /></Field>
          <button type="button" className={btn.primary} onClick={() => void run()} disabled={progress !== null || missingPlan}>
            {progress ? `Running ${progress.done}/${progress.total}…` : "Run replications"}
          </button>
        </div>
        {progress && <progress className="mt-3 w-full" value={progress.done} max={progress.total} aria-label="Simulation progress" />}
        <div className="mt-3"><ErrorBanner error={error} title="A simulation run failed" /></div>
      </Panel>
      {results && results.a.length > 0 && <LabResults a={results.a} b={results.b} />}
    </div>
  );  // prettier-ignore
}

function ci(s: Summary | null, digits = 2): string {
  if (!s) return "—";
  if (s.low === null || s.high === null) return `${fmt(s.mean, digits)} (n=1)`;
  return `${fmt(s.mean, digits)} [${fmt(s.low, digits)}, ${fmt(s.high, digits)}]`;
}

export function LabResults({ a, b }: { a: SimulationRunDetail[]; b: SimulationRunDetail[] }) {
  const paired = b.length === a.length && b.length > 0;
  return (
    <Panel title="Results" subtitle={`${a.length} replication(s) per scenario · mean [95% t-interval]${paired ? " · Δ = B − A, paired by seed" : ""}`}>
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <caption className="sr-only">Replication results</caption>
          <thead>
            <tr className="border-b border-line text-left text-xs text-muted">
              <th scope="col" className="pb-2">KPI</th><th scope="col" className="pb-2 text-right">Scenario A</th>
              {paired && <><th scope="col" className="pb-2 text-right">Scenario B</th><th scope="col" className="pb-2 text-right">Δ (B − A)</th><th scope="col" className="pb-2 text-right">Conclusion</th></>}
            </tr>
          </thead>
          <tbody>
            {LAB_KPIS.map((k) => {
              const va = a.map((r) => kpiValue(r, k.metric));
              const vb = b.map((r) => kpiValue(r, k.metric));
              const d = paired ? pairedDifference(va, vb) : null;
              const significant = d && d.low !== null && d.high !== null && (d.low > 0 || d.high < 0);
              return (
                <tr key={k.metric} className="border-b border-line/60">
                  <th scope="row" className="py-1.5 text-left font-medium">{k.label} ({k.unit})</th>
                  <td className="text-right tabular-nums">{ci(summarize(va))}</td>
                  {paired && <>
                    <td className="text-right tabular-nums">{ci(summarize(vb))}</td>
                    <td className="text-right tabular-nums">{ci(d)}</td>
                    <td className="text-right">{d && d.low !== null ? (significant ? <StatusPill tone="warn" label="differs" /> : <StatusPill tone="neutral" label="no significant difference" />) : "n < 2"}</td>
                  </>}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <p className="mt-3 text-xs text-muted">
        95% intervals use Student&apos;s t with n − 1 degrees of freedom; with few replications they are wide. A significant Δ means the
        interval excludes 0 for this synthetic model, not a prediction for the real port.
      </p>
      <details className="mt-3 text-sm">
        <summary className="cursor-pointer text-accent-700">Individual runs</summary>
        <ul className="mt-2 grid gap-1 sm:grid-cols-2">
          {[...a.map((r) => ["A", r] as const), ...b.map((r) => ["B", r] as const)].map(([s, r]) => (
            <li key={r.id} className="text-xs">
              {s} · run #{r.id} · seed {r.random_seed} · {r.status} ·{" "}
              <Link to={`/digital-twin?run=${r.id}&t=0`} className="text-accent-700 hover:underline">open in digital twin</Link>
            </li>
          ))}
        </ul>
      </details>
    </Panel>
  );  // prettier-ignore
}
