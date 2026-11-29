import { useHealth } from "../../hooks/useHealth";
import { ApiError } from "../../services/apiClient";
import type { ComponentStatus } from "../../types/health";
import { Icon } from "../common/Icon";
import { Panel } from "../common/Panel";
import { StatusPill, type Tone } from "../common/StatusPill";

const COMPONENT_LABELS: Record<string, string> = {
  database: "Database",
  task_queue: "Background job queue",
};

const STATUS_TONE: Record<ComponentStatus, Tone> = { up: "ok", down: "danger", disabled: "neutral" };
const STATUS_LABEL: Record<ComponentStatus, string> = {
  up: "Up",
  down: "Down",
  disabled: "Disabled",
};

/** Live infrastructure status from GET /api/v1/health (measured, not simulated). */
export function SystemStatusPanel() {
  const { data, isPending, isError, error, refetch, isFetching } = useHealth();

  return (
    <Panel
      title="Platform status"
      subtitle="Measured by the backend health endpoint"
      actions={
        <button
          type="button"
          onClick={() => void refetch()}
          disabled={isFetching}
          className="inline-flex items-center gap-1.5 rounded-md border border-line px-2.5 py-1 text-xs font-medium text-navy-800 hover:border-navy-300 hover:bg-navy-50 disabled:opacity-50"
        >
          <Icon name="refresh" className={`h-3.5 w-3.5 ${isFetching ? "animate-spin" : ""}`} />
          {isFetching ? "Refreshing…" : "Refresh"}
        </button>
      }
    >
      {isPending && (
        <p role="status" className="text-sm text-muted">
          Contacting backend…
        </p>
      )}

      {isError && (
        <div role="alert" className="rounded-md border border-l-[3px] border-danger/30 border-l-danger bg-danger-bg px-4 py-3 text-sm">
          <p className="font-semibold text-danger">Backend not reachable</p>
          <p className="mt-1 text-ink">
            {error instanceof ApiError ? error.message : "Unexpected error while contacting the API."}
          </p>
          <p className="mt-2 text-xs text-muted">
            Start it with <code className="font-mono">uvicorn app.main:app --reload --port 8000</code>
          </p>
        </div>
      )}

      {data && (
        <div className="space-y-4">
          <ul aria-label="Infrastructure components" className="divide-y divide-line">
            {Object.entries(data.components).map(([key, c]) => (
              <li key={key} className="py-3 first:pt-0">
                <div className="flex items-center justify-between gap-3">
                  <span className="flex items-center gap-2 text-sm font-semibold text-navy-950">
                    <Icon name={key === "database" ? "database" : "clock"} className="h-4 w-4 text-navy-600" />
                    {COMPONENT_LABELS[key] ?? key}
                  </span>
                  <div className="flex items-center gap-3">
                    <span className="font-mono text-xs text-muted" title="Measured round-trip latency">
                      {c.latency_ms === null ? "—" : `${c.latency_ms.toFixed(1)} ms`}
                    </span>
                    <StatusPill tone={STATUS_TONE[c.status]} label={STATUS_LABEL[c.status]} />
                  </div>
                </div>
                {c.detail && <p className="mt-1 pl-6 text-xs text-muted">{c.detail}</p>}
              </li>
            ))}
          </ul>
          <dl className="grid grid-cols-2 gap-4 rounded-md bg-navy-50 p-3 text-xs sm:grid-cols-3">
            <div>
              <dt className="text-muted">API version</dt>
              <dd className="mt-0.5 font-mono text-ink">{data.version}</dd>
            </div>
            <div>
              <dt className="text-muted">Environment</dt>
              <dd className="mt-0.5 font-mono text-ink">{data.environment}</dd>
            </div>
            <div>
              <dt className="text-muted">Server time (real, UTC)</dt>
              <dd className="mt-0.5 font-mono text-ink">
                {new Date(data.server_time_utc).toISOString().slice(0, 19).replace("T", " ")}
              </dd>
            </div>
          </dl>
        </div>
      )}
    </Panel>
  );
}
