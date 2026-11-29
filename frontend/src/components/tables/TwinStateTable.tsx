import type { TwinState } from "../../types/digitalTwin";
import { vesselStatusLabel } from "../maps/terminalGeometry";

/** Text alternative of the schematic view (berths, cranes, queue). */
export function TwinStateTable({ state }: { state: TwinState }) {
  const vessels = new Map(state.vessels.map((v) => [v.visit_code, v]));
  return (
    <div className="grid grid-cols-1 gap-4 text-sm md:grid-cols-3">
      <table className="w-full">
        <caption className="mb-1.5 text-left text-xs font-semibold text-navy-800">Berths</caption>
        <tbody>
          {state.berths.map((b) => {
            const v = b.occupant ? vessels.get(b.occupant) : undefined;
            return (
              <tr key={b.code} className="border-b border-line/60 last:border-0">
                <th scope="row" className="py-1 pr-2 text-left font-medium">{b.code}</th>
                <td className="py-1">
                  {b.closed ? "closed" : v ? `${v.visit_code}: ${vesselStatusLabel(v)}` : "free"}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
      <table className="w-full">
        <caption className="mb-1.5 text-left text-xs font-semibold text-navy-800">Cranes</caption>
        <tbody>
          {state.cranes.map((c) => (
            <tr key={c.code} className="border-b border-line/60 last:border-0">
              <th scope="row" className="py-1 pr-2 text-left font-medium">{c.code}</th>
              <td className="py-1">
                {c.phase === "WORKING" ? `working on ${c.vessel}` : c.phase === "DOWN" ? `down (${c.down_kind ?? "unavailable"})` : "idle"}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <div>
        <p className="mb-1.5 text-xs font-semibold text-navy-800">Queue (order of arrival)</p>
        {state.queue.length === 0 ? (
          <p className="text-muted">No vessel waiting</p>
        ) : (
          <ol className="list-decimal pl-5">
            {state.queue.map((code) => (
              <li key={code}>
                {code} (priority {vessels.get(code)?.priority})
              </li>
            ))}
          </ol>
        )}
      </div>
    </div>
  );
}
