import type { RunStatus, SimulationRun } from "../../types/simulation";
import { StatusPill, type Tone } from "../common/StatusPill";

const STATUS_TONE: Record<RunStatus, Tone> = {
  COMPLETED: "ok",
  RUNNING: "neutral",
  PENDING: "neutral",
  FAILED: "danger",
  CANCELLED: "warn",
};

export function RecentRunsTable({ runs }: { runs: SimulationRun[] }) {
  return (
    <table className="w-full text-sm">
      <caption className="sr-only">Most recent simulation runs</caption>
      <thead>
        <tr className="border-b border-line text-left text-xs text-muted">
          <th scope="col" className="pb-2 font-medium">Run</th>
          <th scope="col" className="pb-2 font-medium">Dataset</th>
          <th scope="col" className="pb-2 font-medium">Strategy</th>
          <th scope="col" className="pb-2 text-right font-medium">Seed</th>
          <th scope="col" className="pb-2 pl-4 font-medium">Status</th>
          <th scope="col" className="pb-2 font-medium">Created (UTC)</th>
        </tr>
      </thead>
      <tbody>
        {runs.map((run) => (
          <tr key={run.id} className="border-b border-line/60 last:border-0">
            <td className="py-2 font-mono text-xs">#{run.id}</td>
            <td className="py-2 font-mono text-xs">{run.dataset_id}</td>
            <td className="py-2">{run.strategy}</td>
            <td className="py-2 text-right font-mono text-xs tabular-nums">{run.random_seed}</td>
            <td className="py-2 pl-4" title={run.error_message ?? undefined}>
              <StatusPill tone={STATUS_TONE[run.status]} label={run.status.toLowerCase()} />
            </td>
            <td className="py-2 font-mono text-xs text-muted">
              {run.created_at.slice(0, 16).replace("T", " ")}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
