import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { Link } from "react-router";
import { DatasetPicker, useCurrentDataset } from "../../components/common/DatasetPicker";
import { EmptyState, Skeleton } from "../../components/common/EmptyState";
import { Icon } from "../../components/common/Icon";
import { PageHeader } from "../../components/common/PageHeader";
import { Panel, SubHeading } from "../../components/common/Panel";
import { StatusPill, Tag, type Tone } from "../../components/common/StatusPill";
import { DataTable, ErrorBanner, Field, NumberInput, Spinner, btn, inputCls, utc } from "../../components/common/ui";
import { Gantt, type GanttItem } from "../../components/gantt/Gantt";
import { useAccess } from "../../hooks/useAccess";
import { fmt } from "../../lib/stats";
import { optimizationApi } from "../../services/resources";
import type { OptimizationRun, OptimizationRunDetail, PlanRow } from "../../types/models";

const METHODS = [
  { value: "FIFO", label: "FIFO dispatching (baseline heuristic)" },
  { value: "PRIORITY", label: "Priority dispatching (baseline heuristic)" },
  { value: "BAP", label: "CP-SAT: berth allocation (nominal cranes)" },
  { value: "BAP_QCAP", label: "CP-SAT: BAP then crane assignment" },
  { value: "INTEGRATED", label: "CP-SAT: integrated berths + cranes" },
];

export const STATUS_TONE: Record<string, Tone> = {
  OPTIMAL: "ok", FEASIBLE: "ok", TIME_LIMIT: "warn", UNKNOWN: "warn", INFEASIBLE: "danger", MODEL_INVALID: "danger",
};  // prettier-ignore

export function OptimizationPage() {
  const dataset = useCurrentDataset();
  return (
    <>
      <PageHeader
        title="Optimization Center"
        description="Berth allocation (BAP) and quay crane assignment (QCAP) with OR-Tools CP-SAT, compared with FIFO / priority dispatching. Statuses, gaps and objective values are reported exactly as the solver returns them."
        actions={<DatasetPicker />}
      />
      {dataset ? <OptimizationWorkspace key={dataset.id} datasetId={dataset.id} /> : (
        <EmptyState icon="database" title="No dataset selected" description="Generate a dataset first." />
      )}
    </>
  );
}

function OptimizationWorkspace({ datasetId }: { datasetId: number }) {
  const client = useQueryClient();
  const [method, setMethod] = useState("INTEGRATED");
  const [w, setW] = useState<{ alpha: number | ""; beta: number | ""; gamma: number | ""; delta: number | "" }>({ alpha: 1, beta: 0.2, gamma: 0.05, delta: 2 });
  const [slot, setSlot] = useState<number | "">(15);
  const [limit, setLimit] = useState<number | "">(20);
  const solverCap = useAccess().max_solver_time_s;
  const [horizon, setHorizon] = useState<number | "">("");
  const [selected, setSelected] = useState<number | null>(null);
  const [compare, setCompare] = useState<number | null>(null);

  const runs = useQuery({
    queryKey: ["optimizations", datasetId],
    queryFn: ({ signal }) => optimizationApi.list({ dataset_id: datasetId, limit: 50, sort: "-id" }, signal),
  });
  const run = useMutation({
    mutationFn: () => optimizationApi.run({
      dataset_id: datasetId, method,
      parameters: {
        weights: { alpha: Number(w.alpha), beta: Number(w.beta), gamma: Number(w.gamma), delta: Number(w.delta) },
        slot_minutes: Number(slot), time_limit_s: Number(limit), ...(horizon === "" ? {} : { planning_horizon_h: Number(horizon) }),
      },
    }),
    onSuccess: (data) => { setSelected(data.id); void client.invalidateQueries({ queryKey: ["optimizations", datasetId] }); },
  });  // prettier-ignore
  const submit = (e: FormEvent) => { e.preventDefault(); run.mutate(); };  // prettier-ignore
  const shown = selected ?? runs.data?.items[0]?.id ?? null; // latest run by default

  return (
    <div className="grid grid-cols-1 gap-6 xl:grid-cols-3">
      <div className="min-w-0 space-y-6">
        <Panel title="Plan" subtitle={<>Objective <span className="font-medium text-navy-900">Z = α·Σ wᵢ·waiting + β·Σ turnaround + γ·crane-hours + δ·Σ lateness</span> (all in hours)</>}>
          <form onSubmit={submit} className="space-y-4">
            <Field label="Method" htmlFor="opt-method">
              <select id="opt-method" value={method} onChange={(e) => setMethod(e.target.value)} className={inputCls}>
                {METHODS.map((m) => <option key={m.value} value={m.value}>{m.label}</option>)}
              </select>
            </Field>
            <fieldset className="rounded-md border border-line p-3 pt-2">
            <legend className="px-1 text-xs font-semibold text-navy-800">Objective weights</legend>
            <div className="grid grid-cols-4 gap-2">
              {(["alpha", "beta", "gamma", "delta"] as const).map((k) => (
                <Field key={k} label={{ alpha: "α wait", beta: "β turn.", gamma: "γ crane-h", delta: "δ late" }[k]} htmlFor={`w-${k}`}>
                  <NumberInput id={`w-${k}`} value={w[k]} min={0} onChange={(v) => setW((s) => ({ ...s, [k]: v }))} />
                </Field>
              ))}
            </div>
            </fieldset>
            <div className="grid grid-cols-3 gap-2">
              <Field label="Slot (min)" htmlFor="opt-slot"><NumberInput id="opt-slot" value={slot} min={5} max={120} step="5" onChange={setSlot} /></Field>
              <Field label="Time limit (s)" htmlFor="opt-limit" hint={solverCap !== null ? `per solver phase, max ${solverCap} s here` : "per solver phase"}><NumberInput id="opt-limit" value={limit} min={1} max={solverCap ?? 600} onChange={setLimit} /></Field>
              <Field label="Horizon (h)" htmlFor="opt-horizon" hint="empty = automatic"><NumberInput id="opt-horizon" value={horizon} min={1} onChange={setHorizon} /></Field>
            </div>
            <button type="submit" className={`${btn.primary} w-full sm:w-auto`} disabled={run.isPending}>
              {run.isPending ? <Spinner /> : <Icon name="optimization" className="h-4 w-4" />}
              {run.isPending ? "Solving… (up to the time limit per phase)" : "Run planning"}
            </button>
            <ErrorBanner error={run.error} title="Planning request failed" />
          </form>
        </Panel>
        <Panel title="Planning runs" subtitle="Select a run to view it; select a second one to compare">
          {runs.data && (
            <DataTable<OptimizationRun>
              caption="Planning runs"
              rows={runs.data.items}
              columns={[
                { key: "id", header: "Run", render: (r) => <span className="font-semibold tabular-nums text-navy-950">#{r.id}</span> },
                { key: "method", header: "Method / status", render: (r) => (
                  <span className="flex flex-col items-start gap-1"><span className="font-medium">{r.method}</span>
                    {r.solver_status ? <StatusPill tone={STATUS_TONE[r.solver_status] ?? "neutral"} label={r.solver_status} /> : <StatusPill tone="danger" label={r.status} />}
                  </span>
                ) },
                { key: "objective_value", header: "Z (h)", align: "right", render: (r) => fmt(r.objective_value, 1) },
              ]}
              actions={(r) => (
                <span className="inline-flex gap-1">
                  <button type="button" onClick={() => setSelected(r.id)} aria-pressed={shown === r.id}
                          className={`rounded-md px-2 py-1 text-sm font-medium ${shown === r.id ? "bg-navy-800 text-white" : "text-accent-700 hover:bg-accent-50"}`}>View</button>
                  <button type="button" onClick={() => setCompare(compare === r.id ? null : r.id)} aria-pressed={compare === r.id}
                          className={`rounded-md px-2 py-1 text-sm font-medium ${compare === r.id ? "bg-accent-50 text-accent-700 ring-1 ring-accent-600/30" : "text-accent-700 hover:bg-accent-50"}`}>
                    {compare === r.id ? "Uncompare" : "Compare"}
                  </button>
                </span>
              )}
              empty={<p className="text-center text-sm text-muted">No planning run yet for this dataset.</p>}
            />
          )}
        </Panel>
      </div>
      <div className="min-w-0 space-y-6 xl:col-span-2">
        {shown !== null ? <RunView runId={shown} compareId={compare !== shown ? compare : null} /> : (
          <EmptyState icon="optimization" title="No plan yet" description="Run a method or select a previous run." />
        )}
      </div>
    </div>
  );  // prettier-ignore
}

function useRun(id: number | null) {
  return useQuery({
    queryKey: ["optimization", id],
    queryFn: ({ signal }) => optimizationApi.get(id as number, signal),
    enabled: id !== null,
  });
}

function RunView({ runId, compareId }: { runId: number; compareId: number | null }) {
  const main = useRun(runId);
  const other = useRun(compareId);
  if (main.isPending) return <Skeleton label="Loading run…" rows={7} />;
  if (main.isError) return <ErrorBanner error={main.error} />;
  const run = main.data;
  const r = run.result;
  return (
    <>
      <Panel tone="primary" title={`Run #${run.id}: ${run.method}`} subtitle={`${run.solver} · ${utc(run.created_at)}`}
             actions={run.solver_status ? <StatusPill tone={STATUS_TONE[run.solver_status] ?? "neutral"} label={run.solver_status} /> : <StatusPill tone="danger" label={run.status} />}>
        {run.error_message && <p role="alert" className="mb-3 text-sm text-danger">{run.error_message}</p>}
        {r && (
          <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
            <div>
              <SubHeading>Objective (recomputed from the plan)</SubHeading>
              {r.evaluation ? (
                <table className="w-full text-sm">
                  <caption className="sr-only">Objective terms</caption>
                  <tbody>
                    {Object.entries(r.evaluation.terms_h).map(([k, v]) => (
                      <tr key={k} className="border-b border-line/70"><th scope="row" className="py-1.5 text-left font-normal text-muted">{k.replaceAll("_", " ")}</th>
                        <td className="py-1.5 text-right tabular-nums">{fmt(v, 2)}</td></tr>
                    ))}
                    <tr><th scope="row" className="pt-2 text-left font-display text-base font-semibold text-navy-950">Z (hours)</th><td className="pt-2 text-right font-display text-xl font-semibold tabular-nums text-navy-950">{fmt(r.evaluation.objective, 2)}</td></tr>
                  </tbody>
                </table>
              ) : <p className="text-sm text-muted">No plan: the problem has no solution under these settings.</p>}
              {r.comparison && (
                <div className={`mt-3 rounded-md border border-l-[3px] px-3 py-2 ${r.comparison.improvement_pct >= 0 ? "border-ok/25 border-l-ok bg-ok-bg/60" : "border-danger/25 border-l-danger bg-danger-bg/60"}`}>
                  <p className="text-xs text-muted">FIFO baseline Z = {fmt(r.comparison.fifo_objective, 2)} h</p>
                  <strong className={`font-display text-xl font-semibold ${r.comparison.improvement_pct >= 0 ? "text-ok" : "text-danger"}`}>
                    {r.comparison.improvement_pct >= 0 ? "−" : "+"}{fmt(Math.abs(r.comparison.improvement_pct), 1)}% vs FIFO
                  </strong>
                  {!r.comparison.comparable && <span className="block text-xs text-muted">{r.comparison.note}</span>}
                </div>
              )}
            </div>
            <div>
              <SubHeading>Solver phases</SubHeading>
              {r.phases.length === 0 ? <p className="text-sm text-muted">Heuristic: no solver phase.</p> : (
                <table className="w-full text-sm">
                  <caption className="sr-only">Solver phases</caption>
                  <thead><tr className="border-b border-line text-left text-xs text-navy-800"><th scope="col" className="pb-1.5 font-semibold">Phase</th><th scope="col" className="pb-1.5 font-semibold">Status</th><th scope="col" className="pb-1.5 text-right font-semibold">Gap</th><th scope="col" className="pb-1.5 text-right font-semibold">Time</th></tr></thead>
                  <tbody>{r.phases.map((p, i) => (
                    <tr key={i} className="border-b border-line/70"><td className="py-1.5 font-medium">{p.mode}</td>
                      <td><StatusPill tone={STATUS_TONE[p.status] ?? "neutral"} label={p.status} /></td>
                      <td className="text-right tabular-nums">{p.gap === null ? "—" : `${fmt(100 * p.gap, 1)}%`}</td>
                      <td className="text-right tabular-nums">{fmt(p.wall_time_s, 2)} s</td></tr>
                  ))}</tbody>
                </table>
              )}
              <p className="mt-2 text-xs text-muted">
                Feasibility check: {r.feasibility.passed ? "passed" : r.has_solution ? `${r.feasibility.issue_count} issue(s)` : "no plan"} · horizon {fmt(r.horizon_h, 1)} h · {fmt(r.runtime_s, 2)} s total
              </p>
              {r.notes.map((n) => <p key={n} className="mt-1 text-xs text-muted">• {n}</p>)}
              {r.has_solution && (
                <Link to={`/simulation?plan=${run.id}`} className={`${btn.secondary} mt-3`}>
                  <Icon name="simulation" className="h-4 w-4 text-accent-600" />
                  Test this plan in the Simulation Lab
                </Link>
              )}
              {r.diagnostics.length > 0 && (
                <div role="alert" className="mt-3 rounded-md border border-l-[3px] border-danger/30 border-l-danger bg-danger-bg p-3 text-xs">
                  <p className="font-semibold text-danger">Why it is infeasible</p>
                  <ul className="list-disc pl-4">{r.diagnostics.map((d, i) => <li key={i}>{d.message}</li>)}</ul>
                </div>
              )}
            </div>
          </div>
        )}
      </Panel>
      {r && r.plan.length > 0 && <PlanCharts title={`Run #${run.id} ${run.method}`} run={run} />}
      {other.data?.result && other.data.result.plan.length > 0 && <PlanCharts title={`Comparison: run #${other.data.id} ${other.data.method}`} run={other.data} />}
      {other.data && r && other.data.result && <ComparisonTable a={run} b={other.data} />}
    </>
  );  // prettier-ignore
}

export function planToGantt(plan: PlanRow[]): { berths: GanttItem[]; cranes: GanttItem[]; berthLanes: string[]; craneLanes: string[]; end: number } {
  const berths: GanttItem[] = plan.map((p) => ({
    id: p.visit_code, lane: p.berth_code, start: p.berth_start_h, end: p.departure_h,
    inner: [p.handling_start_h, p.handling_end_h], label: p.visit_code.replace("VIS-", ""),
    tooltip: `${p.visit_code} at ${p.berth_code}: berth ${fmt(p.berth_start_h, 2)}–${fmt(p.departure_h, 2)} h, handling ${fmt(p.handling_start_h, 2)}–${fmt(p.handling_end_h, 2)} h, ${p.n_cranes} crane(s)${p.cranes.length ? ` ${p.cranes.join(", ")}` : ""}`,
  }));  // prettier-ignore
  const cranes: GanttItem[] = plan.flatMap((p) => p.cranes.map((c) => ({
    id: `${p.visit_code}-${c}`, lane: c, start: p.handling_start_h, end: p.handling_end_h,
    inner: [p.handling_start_h, p.handling_end_h] as [number, number], label: p.visit_code.replace("VIS-", ""),
    tooltip: `${c} works on ${p.visit_code} (${p.berth_code}) ${fmt(p.handling_start_h, 2)}–${fmt(p.handling_end_h, 2)} h`, emphasis: true,
  })));  // prettier-ignore
  return {
    berths, cranes,
    berthLanes: [...new Set(plan.map((p) => p.berth_code))].sort(),
    craneLanes: [...new Set(plan.flatMap((p) => p.cranes))].sort(),
    end: Math.max(...plan.map((p) => p.departure_h), 1),
  };  // prettier-ignore
}

function PlanCharts({ title, run }: { title: string; run: OptimizationRunDetail }) {
  const plan = run.result!.plan;
  const g = planToGantt(plan);
  return (
    <Panel title={`${title}: berth plan`} subtitle="Light bar = berth occupation (mooring to departure), dark = cargo handling. Hover or focus a bar for details.">
      <Gantt title="Berth allocation" lanes={g.berthLanes.map((b) => ({ id: b, label: b }))} items={g.berths} end={g.end} />
      {run.result!.crane_identities ? (
        <div className="mt-4">
          <SubHeading>Crane schedule</SubHeading>
          <Gantt title="Quay crane assignment" lanes={g.craneLanes.map((c) => ({ id: c, label: c }))} items={g.cranes} end={g.end} />
        </div>
      ) : (
        <p className="mt-2 text-xs text-muted">BAP plans use nominal crane capacity: crane identities are assigned by BAP_QCAP or INTEGRATED.</p>
      )}
    </Panel>
  );
}

function ComparisonTable({ a, b }: { a: OptimizationRunDetail; b: OptimizationRunDetail }) {
  const ma = a.result?.evaluation?.metrics ?? {};
  const mb = b.result?.evaluation?.metrics ?? {};
  const keys = ["avg_waiting_h", "max_waiting_h", "avg_turnaround_h", "late_vessels", "makespan_h", "avg_cranes_per_vessel"];
  return (
    <Panel title="Side-by-side" subtitle="Plan metrics recomputed from each plan (same evaluator)">
      <table className="w-full text-sm">
        <caption className="sr-only">Plan comparison</caption>
        <thead><tr className="border-b border-line text-left text-xs text-navy-800"><th scope="col" className="pb-1.5 font-semibold">Metric</th><th scope="col" className="pb-1.5 text-right font-semibold"><Tag>#{a.id} {a.method}</Tag></th><th scope="col" className="pb-1.5 text-right font-semibold"><Tag>#{b.id} {b.method}</Tag></th></tr></thead>
        <tbody>
          <tr className="border-b border-line/70"><th scope="row" className="py-1.5 text-left font-semibold text-navy-950">Z (h)</th><td className="text-right tabular-nums">{fmt(a.objective_value, 2)}</td><td className="text-right tabular-nums">{fmt(b.objective_value, 2)}</td></tr>
          {keys.map((k) => (
            <tr key={k} className="border-b border-line/70"><th scope="row" className="py-1.5 text-left font-normal text-muted">{k.replaceAll("_", " ")}</th>
              <td className="text-right tabular-nums">{fmt(ma[k], 2)}</td><td className="text-right tabular-nums">{fmt(mb[k], 2)}</td></tr>
          ))}
        </tbody>
      </table>
      {a.dataset_id !== b.dataset_id && <p className="mt-2 text-xs text-warn">Different datasets: not comparable.</p>}
    </Panel>
  );  // prettier-ignore
}
