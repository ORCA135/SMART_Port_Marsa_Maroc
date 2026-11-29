import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router";
import { TimeChart } from "../../components/charts/charts";
import { KpiTiles } from "../../components/charts/KpiTiles";
import { StatusPill } from "../../components/common/StatusPill";
import { EmptyState } from "../../components/common/EmptyState";
import { PageHeader } from "../../components/common/PageHeader";
import { Panel } from "../../components/common/Panel";
import { SystemStatusPanel } from "../../components/system/SystemStatusPanel";
import { RecentRunsTable } from "../../components/tables/RecentRunsTable";
import { useLatestCompletedRun, useRecentRuns } from "../../hooks/useSimulations";
import { deriveAlerts } from "../../lib/alerts";
import { simulationApi } from "../../services/resources";
import type { SimulationRunDetail } from "../../types/simulation";

function OperationalKpis() {
  const { data: run, isPending, isError } = useLatestCompletedRun();

  if (isPending) {
    return <p role="status" className="text-sm text-muted">Loading the latest simulation…</p>;
  }
  if (isError) {
    return (
      <p role="alert" className="text-sm text-danger">
        Simulation results could not be loaded from the API.
      </p>
    );
  }
  if (!run) {
    return (
      <EmptyState
        title="No completed simulation yet"
        description="KPIs are computed by the KPI engine from a verified simulation run. Generate a dataset, then run POST /api/v1/simulations (see the API documentation)."
      />
    );
  }
  const windowH = run.kpis.find((k) => k.metric === "observation_window_h")?.value;
  return (
    <>
      <p className="mb-4 text-xs text-muted">
        Run #{run.id} · dataset {run.dataset_id} · {run.strategy} · seed {run.random_seed}
        {windowH != null && <> · simulated window {windowH.toFixed(1)} h</>} · single run, no
        confidence interval (replicate in the{" "}
        <Link to="/simulation" className="text-accent-700 hover:underline">Simulation Lab</Link>)
      </p>
      <KpiTiles kpis={run.kpis} />
    </>
  );
}

function CongestionAlerts({ run }: { run: SimulationRunDetail }) {
  const alerts = deriveAlerts(run.kpis);
  if (alerts.length === 0) {
    return <p className="text-sm text-muted">No alert rule triggered for run #{run.id}.</p>;
  }
  return (
    <ul className="space-y-2">
      {alerts.map((a) => (
        <li key={a.id} className="text-sm">
          <StatusPill tone={a.level} label={a.title} />
          <p className="mt-0.5 text-xs text-ink">{a.explanation}</p>
        </li>
      ))}
    </ul>
  );
}

function ThroughputTrend({ runId }: { runId: number }) {
  const ts = useQuery({
    queryKey: ["timeseries", runId, 24],
    queryFn: ({ signal }) => simulationApi.timeseries(runId, 24, signal),
  });
  if (ts.isPending) return <p role="status" className="text-sm text-muted">Loading trend…</p>;
  if (ts.isError) return <p role="alert" className="text-sm text-danger">Trend could not be loaded.</p>;
  const rows = ts.data.rows.map((r) => ({ day: r.end_h / 24, moves: r.moves, avg_queue: r.avg_queue }));
  return (
    <TimeChart
      title={`Moves per simulated day, run #${runId}`}
      data={rows}
      xKey="day"
      xLabel="Simulated day"
      unit="moves"
      series={[{ key: "moves", label: "Moves" }]}
    />
  );
}

function LatestRunInsights() {
  const { data: run } = useLatestCompletedRun();
  if (!run) return null;
  return (
    <>
      <Panel title="Congestion alerts" subtitle={`Rules applied to the KPIs of run #${run.id}`}>
        <CongestionAlerts run={run} />
      </Panel>
      <Panel title="Throughput trend" subtitle="Recomputed from the stored event log">
        <ThroughputTrend runId={run.id} />
      </Panel>
    </>
  );
}

function RecentRuns() {
  const { data, isPending, isError } = useRecentRuns(5);
  if (isPending) return <p role="status" className="text-sm text-muted">Loading runs…</p>;
  if (isError) {
    return (
      <p role="alert" className="text-sm text-danger">
        Simulation runs could not be loaded from the API.
      </p>
    );
  }
  if (data.items.length === 0) {
    return (
      <EmptyState
        title="No simulation runs yet"
        description="Each run is listed with its dataset, strategy, random seed and status."
      />
    );
  }
  return <RecentRunsTable runs={data.items} />;
}

export function DashboardPage() {
  return (
    <>
      <PageHeader
        title="Executive Overview"
        description="Operational KPIs and recent runs for the synthetic terminal. Every value comes from a stored, verified simulation run; nothing is shown before a run exists."
      />

      <div className="grid gap-6 xl:grid-cols-3">
        <div className="space-y-6 xl:col-span-2">
          <Panel
            title="Operational KPIs"
            subtitle="Latest completed simulation run (simulated time, synthetic data)"
          >
            <OperationalKpis />
          </Panel>

          <LatestRunInsights />

          <Panel title="Recent simulation runs">
            <RecentRuns />
          </Panel>
        </div>

        <div className="space-y-6">
          <SystemStatusPanel />
          <Panel title="About the data">
            <div className="space-y-2 text-sm text-ink">
              <p>
                This platform models a <strong>synthetic</strong> container terminal inspired by the
                operational context of the Port of Casablanca.
              </p>
              <p className="text-muted">
                It is not connected to Marsa Maroc systems, and its parameters are configurable
                assumptions, not actual port capacity figures.
              </p>
            </div>
          </Panel>
        </div>
      </div>
    </>
  );
}
