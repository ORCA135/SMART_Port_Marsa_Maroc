import type { RunStatus, SimulationRun } from "../../types/simulation";
import { Link } from "react-router";
import { StatusPill, Tag, type Tone } from "../common/StatusPill";

const STATUS_TONE: Record<RunStatus, Tone> = {
  COMPLETED: "ok",
  RUNNING: "neutral",
  PENDING: "neutral",
  FAILED: "danger",
  CANCELLED: "warn",
};

export function RecentRunsTable({ runs }: { runs: SimulationRun[] }) {
  return (
    <div className="relative overflow-x-auto rounded-md border border-line">
    <table className="w-full text-sm">
      <caption className="sr-only">Most recent simulation runs</caption>
      <thead>
        <tr className="border-b border-line bg-navy-50 text-left text-xs text-navy-800">
          <th scope="col" className="px-3 py-2 font-semibold">Run</th>
          <th scope="col" className="px-3 py-2 font-semibold">Dataset</th>
          <th scope="col" className="px-3 py-2 font-semibold">Strategy</th>
          <th scope="col" className="px-3 py-2 text-right font-semibold">Seed</th>
          <th scope="col" className="px-3 py-2 font-semibold">Status</th>
          <th scope="col" className="px-3 py-2 font-semibold">Created (UTC)</th>
          <th scope="col" className="px-3 py-2 text-right font-semibold"><span className="sr-only">Replay</span></th>
        </tr>
      </thead>
      <tbody>
        {runs.map((run) => (
          <tr key={run.id} className="border-b border-line/70 last:border-0 hover:bg-accent-50/50">
            <td className="px-3 py-2 font-semibold tabular-nums text-navy-950">#{run.id}</td>
            <td className="px-3 py-2 tabular-nums">{run.dataset_id}</td>
            <td className="px-3 py-2"><Tag>{run.strategy}</Tag></td>
            <td className="px-3 py-2 text-right tabular-nums">{run.random_seed}</td>
            <td className="px-3 py-2" title={run.error_message ?? undefined}>
              <StatusPill tone={STATUS_TONE[run.status]} label={run.status.toLowerCase()} />
            </td>
            <td className="px-3 py-2 tabular-nums text-muted">
              {run.created_at.slice(0, 16).replace("T", " ")}
            </td>
            <td className="px-3 py-2 text-right">
              {run.status === "COMPLETED" && (
                <Link to={`/digital-twin?run=${run.id}&t=0`} className="text-sm font-medium text-accent-700 hover:underline">
                  Replay<span className="sr-only"> run #{run.id} in the digital twin</span>
                </Link>
              )}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
    </div>
  );
}
