import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { MeterList } from "../../components/charts/charts";
import { Skeleton } from "../../components/common/EmptyState";
import { Icon } from "../../components/common/Icon";
import { PageHeader } from "../../components/common/PageHeader";
import { Panel } from "../../components/common/Panel";
import { StatusPill, type Tone } from "../../components/common/StatusPill";
import { DataTable, ErrorBanner, Field, NumberInput, Spinner, btn, inputCls, utc } from "../../components/common/ui";
import { useAccess } from "../../hooks/useAccess";
import { fmt } from "../../lib/stats";
import { predictionApi, simulationApi } from "../../services/resources";
import type { MLModel, RunPredictions } from "../../types/models";

/** Same wording as the backend's `intelligence.prediction.LIMITATIONS`. */
export const PREDICTION_LIMITATIONS =
  "Trained exclusively on synthetic data produced by this platform's generator and SimPy " +
  "simulation (FIFO berth policy). Predictions reflect the synthetic assumptions, not real " +
  "Port of Casablanca / Marsa Maroc operations, and have not been validated against real " +
  "data. Do not use them for operational decisions.";

const RISK_TONE: Record<string, Tone> = { LOW: "ok", MEDIUM: "warn", HIGH: "danger" };

export function headlineMetric(m: MLModel): { label: string; value: number | null; ci: string } {
  const t = m.metrics.test;
  const ci = t.bootstrap_ci ? `[${fmt(t.bootstrap_ci.low, 3)}, ${fmt(t.bootstrap_ci.high, 3)}]` : "";
  return m.task === "WAITING_TIME_H"
    ? { label: "Test MAE (h)", value: (t.mae_h as number | undefined) ?? null, ci }
    : { label: "Test macro-F1", value: (t.macro_f1 as number | undefined) ?? null, ci };
}

export function PredictionsPage() {
  const [selected, setSelected] = useState<number | null>(null);
  const models = useQuery({ queryKey: ["ml-models"], queryFn: ({ signal }) => predictionApi.models({ limit: 100 }, signal) });
  const chosen = models.data?.items.find((m) => m.id === selected) ?? models.data?.items.find((m) => m.is_active) ?? null;
  return (
    <>
      <PageHeader
        title="AI Congestion Prediction"
        description="Vessel waiting-time regression and congestion-risk classification (LOW < 1 h ≤ MEDIUM < 12 h ≤ HIGH), trained on synthetic data only and evaluated on a later, time-separated test period."
      />
      <section aria-labelledby="ml-limitations" className="mb-6 flex gap-3 rounded-lg border border-l-4 border-warn/35 border-l-warn bg-warn-bg px-5 py-4">
        <Icon name="warning" className="mt-0.5 h-5 w-5 shrink-0 text-warn" strokeWidth={2} />
        <div>
          <h2 id="ml-limitations" className="font-display text-title font-semibold text-warn">Model limitations</h2>
          <p className="mt-1 max-w-4xl text-sm text-ink">{PREDICTION_LIMITATIONS}</p>
        </div>
      </section>
      <div className="grid grid-cols-1 gap-6 xl:grid-cols-3">
        <div className="min-w-0 space-y-6 xl:col-span-2">
          <Panel tone="primary" title="Model registry" subtitle="Every candidate is stored; the validation-selected model per task is activated after training.">
            {models.isError && <ErrorBanner error={models.error} title="Models could not be loaded" />}
            {models.isPending ? <Skeleton label="Loading…" rows={6} /> : models.data && (
              <DataTable<MLModel>
                caption="Trained models"
                rows={models.data.items}
                columns={[
                  { key: "id", header: "Id", render: (m) => <span className="font-semibold tabular-nums text-navy-950">#{m.id}</span> },
                  { key: "task", header: "Task", render: (m) => <span className="whitespace-nowrap">{m.task === "WAITING_TIME_H" ? "Waiting time" : "Congestion risk"}</span> },
                  { key: "algorithm", header: "Algorithm", render: (m) => <span className="font-medium">{m.algorithm}</span> },
                  { key: "metric", header: "Test metric [95% CI]", align: "right", render: (m) => {
                    const h = headlineMetric(m);
                    return <span className="whitespace-nowrap">{h.label.replace("Test ", "")} <span className="font-semibold text-navy-950">{fmt(h.value, 3)}</span><br /><span className="text-xs text-muted">{h.ci}</span></span>;
                  } },
                  { key: "flags", header: "State", render: (m) => (
                    <span className="flex flex-wrap gap-1">
                      {m.is_active && <StatusPill tone="ok" label="active" />}
                      {m.selected_on_validation && <StatusPill tone="neutral" label="selected on validation" />}
                      {m.kind === "baseline" && <StatusPill tone="neutral" label="baseline" />}
                    </span>
                  ) },
                ]}
                actions={(m) => (
                  <button type="button" onClick={() => setSelected(m.id)} aria-pressed={chosen?.id === m.id}
                          className={`rounded-md px-2 py-1 text-sm font-medium ${chosen?.id === m.id ? "bg-accent-50 text-accent-700 ring-1 ring-accent-600/30" : "text-accent-700 hover:bg-accent-50"}`}>
                    Details
                  </button>
                )}
                empty={<p className="text-center text-sm text-muted">No model trained yet: use “Train models”.</p>}
              />
            )}
          </Panel>
          {chosen && <ModelDetail key={chosen.id} model={chosen} />}
        </div>
        <div className="min-w-0 space-y-6">
          <TrainPanel onTrained={setSelected} />
          <RunPredictionPanel />
        </div>
      </div>
    </>
  );  // prettier-ignore
}

function TrainPanel({ onTrained }: { onTrained: (id: number | null) => void }) {
  const client = useQueryClient();
  const cap = useAccess().max_training_episodes;
  const [episodes, setEpisodes] = useState<number | "">(80);
  // a deployment limit lowers the default; it never raises what the operator typed
  useEffect(() => {
    if (cap !== null) setEpisodes((e) => (e === "" || e > cap ? cap : e));
  }, [cap]);
  const [seed, setSeed] = useState<number | "">(1000);
  const train = useMutation({
    mutationFn: () => predictionApi.train({ episodes: Number(episodes), base_seed: Number(seed) }),
    onSuccess: (r) => {
      onTrained(r.models.find((m) => m.is_active)?.id ?? null);
      void client.invalidateQueries({ queryKey: ["ml-models"] });
    },
  });
  return (
    <Panel title="Train models" subtitle="Simulates synthetic 30-day episodes, builds leakage-safe features at each arrival, then trains baseline, linear, RF and XGBoost candidates.">
      <div className="grid grid-cols-2 gap-3">
        <Field label="Episodes" htmlFor="ml-episodes" hint={`12–${cap ?? 200} (time-aware split needs whole 4-episode regime cycles); runs synchronously${cap !== null ? `; this deployment allows at most ${cap}` : ""}`}><NumberInput id="ml-episodes" value={episodes} min={12} max={cap ?? 200} step="1" onChange={setEpisodes} /></Field>
        <Field label="Base seed" htmlFor="ml-seed"><NumberInput id="ml-seed" value={seed} min={0} step="1" onChange={setSeed} /></Field>
      </div>
      <button type="button" className={`${btn.primary} mt-4`} disabled={train.isPending} onClick={() => train.mutate()}>
        {train.isPending && <Spinner />}
        {train.isPending ? "Training… (this blocks until done)" : "Train models"}
      </button>
      {train.data && <p role="status" className="mt-2 text-xs font-medium text-ok">Training run {train.data.training_run}: {train.data.models.length} models stored.</p>}
      <div className="mt-2"><ErrorBanner error={train.error} title="Training failed" /></div>
    </Panel>
  );  // prettier-ignore
}

function ModelDetail({ model }: { model: MLModel }) {
  const client = useQueryClient();
  const activate = useMutation({
    mutationFn: () => predictionApi.activate(model.id),
    onSuccess: () => void client.invalidateQueries({ queryKey: ["ml-models"] }),
  });
  const t = model.metrics.test;
  const v = model.metrics.validation;
  const regression = model.task === "WAITING_TIME_H";
  const keys = regression ? ["mae_h", "rmse_h", "r2", "mae_h_waiting_vessels", "n"] : ["macro_f1", "accuracy", "roc_auc_ovr_macro", "n"];
  const cm = t.confusion_matrix;
  return (
    <Panel title={`Model #${model.id}: ${model.algorithm}`} subtitle={`${model.version} · training run ${model.training_run} · ${utc(model.created_at)}`}
           actions={model.is_active ? <StatusPill tone="ok" label="active" /> : <button type="button" className={btn.secondary} onClick={() => activate.mutate()} disabled={activate.isPending}>Activate</button>}>
      <ErrorBanner error={activate.error} title="Activation failed" />
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        <div>
          <table className="w-full text-sm">
            <caption className="mb-2 text-left text-xs font-semibold text-navy-800">Metrics (validation vs held-out test)</caption>
            <thead><tr className="border-b border-line text-left text-xs text-navy-800"><th scope="col" className="pb-1.5 font-semibold">Metric</th><th scope="col" className="pb-1.5 text-right font-semibold">Validation</th><th scope="col" className="pb-1.5 text-right font-semibold">Test</th></tr></thead>
            <tbody>{keys.map((k) => (
              <tr key={k} className="border-b border-line/70"><th scope="row" className="py-1.5 text-left font-normal text-ink">{k.replaceAll("_", " ")}</th>
                <td className="text-right tabular-nums text-muted">{fmt(v[k] as number, 3)}</td><td className="text-right font-semibold tabular-nums text-navy-950">{fmt(t[k] as number, 3)}</td></tr>
            ))}</tbody>
          </table>
          {t.bootstrap_ci && <p className="mt-2 text-xs text-muted">95% bootstrap interval of test {t.bootstrap_ci.metric}: [{fmt(t.bootstrap_ci.low, 3)}, {fmt(t.bootstrap_ci.high, 3)}]</p>}
          {cm && <ConfusionMatrix labels={cm.labels} rows={cm.rows_true_cols_predicted} />}
        </div>
        <div>
          {model.metrics.importances.length > 0 ? (
            <MeterList title={`Permutation importance on test (${regression ? "MAE increase, h" : "macro-F1 decrease"})`}
                       rows={model.metrics.importances.slice(0, 10).map((r) => ({ label: r.feature, value: r.importance_mean }))} />
          ) : <p className="text-sm text-muted">Importances are computed for the selected model of each task only.</p>}
        </div>
      </div>
    </Panel>
  );  // prettier-ignore
}

function RunPredictionPanel() {
  const runs = useQuery({ queryKey: ["simulations", "completed"], queryFn: ({ signal }) => simulationApi.list({ status: "COMPLETED", limit: 50, sort: "-id" }, signal) });
  const [runId, setRunId] = useState<number | "">("");
  const predict = useMutation({ mutationFn: (id: number) => predictionApi.forRun(id) });
  return (
    <Panel title="Predict for a simulation run" subtitle="Each visit is scored from the terminal state at its arrival, then compared with what happened in that run.">
      <Field label="Completed simulation run" htmlFor="ml-run">
        <select id="ml-run" className={inputCls} value={runId} onChange={(e) => setRunId(e.target.value === "" ? "" : Number(e.target.value))}>
          <option value="">{runs.isPending ? "Loading…" : "Choose a run…"}</option>
          {runs.data?.items.map((r) => <option key={r.id} value={r.id}>#{r.id} · dataset {r.dataset_id} · {r.strategy} · seed {r.random_seed}</option>)}
        </select>
      </Field>
      <button type="button" className={`${btn.primary} mt-4`} disabled={runId === "" || predict.isPending} onClick={() => runId !== "" && predict.mutate(runId)}>
        {predict.isPending && <Spinner />}
        {predict.isPending ? "Predicting…" : "Predict with active models"}
      </button>
      <div className="mt-2"><ErrorBanner error={predict.error} title="Prediction failed" /></div>
      {predict.data && <RunPredictionResult data={predict.data} />}
    </Panel>
  );  // prettier-ignore
}

function RunPredictionResult({ data }: { data: RunPredictions }) {
  const a = data.agreement_with_simulation as Record<string, number | string>;
  return (
    <div className="mt-4 space-y-3">
      <p className="text-xs text-muted">Models: #{data.waiting_model.id} {data.waiting_model.algorithm} (waiting), #{data.risk_model.id} {data.risk_model.algorithm} (risk)</p>
      <dl className="grid grid-cols-2 overflow-hidden rounded-md border border-line bg-line text-sm [gap:1px]">
        <div className="bg-panel px-3 py-2"><dt className="text-xs text-muted">Visits compared</dt><dd className="font-display text-lg font-semibold tabular-nums text-navy-950">{fmt(a.visits_compared as number, 0)}</dd></div>
        <div className="bg-panel px-3 py-2"><dt className="text-xs text-muted">MAE vs this run (h)</dt><dd className="font-display text-lg font-semibold tabular-nums text-navy-950">{fmt(a.mae_h as number, 3)}</dd></div>
        <div className="bg-panel px-3 py-2"><dt className="text-xs text-muted">Risk accuracy</dt><dd className="font-display text-lg font-semibold tabular-nums text-navy-950">{fmt(a.risk_accuracy as number, 3)}</dd></div>
        <div className="bg-panel px-3 py-2"><dt className="text-xs text-muted">Risk macro-F1</dt><dd className="font-display text-lg font-semibold tabular-nums text-navy-950">{fmt(a.risk_macro_f1 as number, 3)}</dd></div>
      </dl>
      <p className="text-xs text-muted">{String(a.note ?? "")}</p>
      <div className="relative max-h-80 overflow-auto rounded-md border border-line">
        <table className="w-full text-xs">
          <caption className="sr-only">Per-visit predictions</caption>
          <thead className="sticky top-0 z-10 bg-navy-50"><tr className="border-b border-line text-left text-navy-800"><th scope="col" className="px-2 py-1.5 font-semibold">Visit</th><th scope="col" className="px-2 py-1.5 text-right font-semibold">Pred. wait</th><th scope="col" className="px-2 py-1.5 text-right font-semibold">Sim. wait</th><th scope="col" className="px-2 py-1.5 font-semibold">Pred. risk</th><th scope="col" className="px-2 py-1.5 font-semibold">Sim. risk</th></tr></thead>
          <tbody>{data.items.map((i) => (
            <tr key={i.visit_code} className="border-b border-line/60 last:border-0">
              <td className="px-2 py-1 font-medium">{i.visit_code}</td>
              <td className="px-2 text-right tabular-nums">{fmt(i.predicted_waiting_h, 2)}</td>
              <td className="px-2 text-right tabular-nums">{fmt(i.simulated_waiting_h, 2)}</td>
              <td className="px-2"><StatusPill tone={RISK_TONE[i.predicted_risk] ?? "neutral"} label={i.predicted_risk} /></td>
              <td className="px-2">{i.simulated_risk ? <StatusPill tone={RISK_TONE[i.simulated_risk] ?? "neutral"} label={i.simulated_risk} /> : "—"}</td>
            </tr>
          ))}</tbody>
        </table>
      </div>
    </div>
  );  // prettier-ignore
}

/**
 * Confusion matrix as a single-hue heatmap: cell shade = share of the true class (row), so each
 * row reads as "where did this class go". The count is always printed; colour is secondary.
 */
function ConfusionMatrix({ labels, rows }: { labels: string[]; rows: number[][] }) {
  return (
    <table className="mt-5 border-separate text-xs [border-spacing:3px]">
      <caption className="mb-1.5 text-left font-semibold text-navy-800">Test confusion matrix (rows = true, columns = predicted)</caption>
      <thead><tr><td />{labels.map((l) => <th key={l} scope="col" className="px-2 pb-1 text-center font-semibold text-navy-800">{l}</th>)}</tr></thead>
      <tbody>{rows.map((row, i) => {
        const total = row.reduce((x, y) => x + y, 0) || 1;
        return (
          <tr key={i}><th scope="row" className="pr-2 text-left font-semibold text-navy-800">{labels[i]}</th>
            {row.map((c, j) => {
              const share = c / total;
              return (
                <td key={j} title={`${(100 * share).toFixed(0)}% of true ${labels[i]}`}
                    className={`h-9 min-w-14 rounded-md px-2 text-center tabular-nums ${i === j ? "font-semibold" : ""} ${share >= 0.9 ? "text-white" : "text-ink"}`}
                    style={{ background: `color-mix(in oklab, var(--color-accent-600) ${Math.round(8 + 82 * share)}%, var(--color-navy-50))` }}>
                  {c}
                </td>
              );
            })}</tr>
        );
      })}</tbody>
    </table>
  );
}
