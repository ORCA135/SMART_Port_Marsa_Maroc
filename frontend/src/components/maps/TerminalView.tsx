import type { ReactElement } from "react";
import type { TwinLayout, TwinState } from "../../types/digitalTwin";
import { VIEW, terminalGeometry, vesselStatusLabel } from "./terminalGeometry";

/**
 * Schematic 2D terminal (SVG). Purely presentational: it renders a twin state and never
 * computes simulation logic. Not a survey-accurate map. Every status has a text label.
 */
export function TerminalView({ layout, state }: { layout: TwinLayout; state: TwinState }) {
  const g = terminalGeometry(layout, state);
  const s = state.summary;
  const ratio = s.yard_occupancy_ratio ?? 0;
  const yardFill = Math.min(1, ratio) * g.quayWidth;
  const hiddenQueue = state.queue.length - g.anchorage.filter((h) => h.vessel.phase === "WAITING").length;
  const description =
    `At simulated hour ${state.time_h.toFixed(1)}: ${s.queue_length} vessel(s) waiting, ` +
    `${s.berths_occupied} of ${s.berths_total} berths occupied, ${s.cranes_working} cranes working, ` +
    `${s.cranes_down} down, yard ${(100 * ratio).toFixed(1)}% full.`;

  return (
    <svg
      viewBox={`0 0 ${VIEW.width} ${VIEW.height}`}
      className="h-auto w-full"
      role="img"
      aria-labelledby="twin-title twin-desc"
    >
      <title id="twin-title">Schematic terminal view</title>
      <desc id="twin-desc">{description}</desc>

      {/* water */}
      <rect x={0} y={0} width={VIEW.width} height={VIEW.quayY} className="fill-navy-100" />
      <text x={g.quayX} y={VIEW.anchorageY + 8} className="fill-navy-700 text-[11px] font-semibold">
        Anchorage, waiting for a berth ({s.queue_length})
        {hiddenQueue > 0 ? ` (+${hiddenQueue} not drawn)` : ""}
      </text>
      <line x1={g.quayX} x2={g.quayX + g.quayWidth} y1={VIEW.anchorageY + 66} y2={VIEW.anchorageY + 66}
            className="stroke-navy-200" strokeDasharray="4 4" />

      {g.anchorage.map((h) => (
        <g key={h.vessel.visit_code}>
          <Hull x={h.x} y={h.y} width={h.width} waiting />
          <text x={h.x + h.width / 2} y={h.y + 30} textAnchor="middle" className="fill-ink text-[10px]">
            {h.vessel.visit_code.replace("VIS-", "")} · P{h.vessel.priority}
          </text>
        </g>
      ))}

      {/* crane park */}
      <rect x={g.parkX} y={VIEW.craneY - 64} width={VIEW.width - g.parkX - VIEW.margin} height={150}
            rx={6} className="fill-panel stroke-line" />
      <text x={g.parkX + 10} y={VIEW.craneY - 48} className="fill-muted text-[10px] font-semibold">
        Cranes not assigned
      </text>

      {/* berthed vessels */}
      {g.berthed.map((h) => (
        <g key={h.vessel.visit_code}>
          <Hull x={h.x} y={h.y} width={h.width} blocked={h.vessel.blocked_by_yard} />
          <text x={h.x + 6} y={h.y + 14} className="fill-white text-[10px] font-semibold">
            {h.vessel.visit_code}
            {h.width >= 150 ? ` · ${vesselStatusLabel(h.vessel)}` : ""}
          </text>
          <rect x={h.x} y={h.y + 24} width={h.width} height={4} className="fill-navy-200" />
          <rect
            x={h.x}
            y={h.y + 24}
            width={h.vessel.moves_total ? (h.width * h.vessel.moves_done) / h.vessel.moves_total : 0}
            height={4}
            className="fill-accent-500"
          />
          {h.width < 150 && (
            <text x={h.x + h.width / 2} y={h.y - 8} textAnchor="middle" className="fill-ink text-[10px]">
              {vesselStatusLabel(h.vessel)}
            </text>
          )}
        </g>
      ))}

      {/* cranes */}
      {g.cranes.map((c) => (
        <g key={c.code}>
          <Crane x={c.x} y={c.y} phase={c.phase} />
          <text x={c.x} y={c.y - 5} textAnchor="middle"
                className={`text-[9px] ${c.phase === "DOWN" ? "fill-danger font-semibold" : "fill-muted"}`}>
            {c.code}
            {c.phase === "DOWN" ? " DOWN" : ""}
          </text>
        </g>
      ))}

      {/* quay and berths */}
      <rect x={g.quayX} y={VIEW.quayY} width={g.quayWidth} height={10} className="fill-navy-700" />
      {g.berths.map((b) => (
        <g key={b.code}>
          <rect x={b.x} y={VIEW.quayY - 4} width={b.width} height={4}
                className={b.closed ? "fill-danger" : b.occupant ? "fill-accent-600" : "fill-navy-200"} />
          <text x={b.x + 4} y={VIEW.berthLabelY} className="fill-ink text-[11px] font-semibold">
            {b.code}
          </text>
          <text x={b.x + 4} y={VIEW.berthLabelY + 14} className={`text-[10px] ${b.closed ? "fill-danger" : "fill-muted"}`}>
            {b.closed ? "CLOSED" : b.occupant ? "occupied" : "free"}
          </text>
        </g>
      ))}

      {/* yard (aggregate) */}
      <text x={g.quayX} y={VIEW.yardY - 8} className="fill-ink text-[11px] font-semibold">
        Container yard (aggregate): {s.yard_occupancy.toLocaleString("en-US")} /{" "}
        {s.yard_capacity.toLocaleString("en-US")} ({(100 * ratio).toFixed(1)}%)
        {s.vessels_blocked_by_yard ? `, ${s.vessels_blocked_by_yard} vessel(s) blocked` : ""}
      </text>
      <rect x={g.quayX} y={VIEW.yardY} width={g.quayWidth} height={VIEW.yardHeight} rx={4}
            className="fill-surface stroke-line" />
      <rect x={g.quayX} y={VIEW.yardY} width={yardFill} height={VIEW.yardHeight} rx={4}
            className={ratio >= 0.9 ? "fill-warn" : "fill-navy-600"} opacity={0.85} />
      {layout.yard.zones.reduce<{ x: number; out: ReactElement[] }>(
        (acc, z, i) => {
          const w = (z.capacity / Math.max(1, layout.yard.capacity)) * g.quayWidth;
          if (i > 0) {
            acc.out.push(<line key={z.code} x1={acc.x} x2={acc.x} y1={VIEW.yardY} y2={VIEW.yardY + VIEW.yardHeight}
                               className="stroke-panel" strokeWidth={2} />);
          }
          acc.out.push(<text key={`${z.code}-l`} x={acc.x + 6} y={VIEW.yardY + VIEW.yardHeight + 14}
                             className="fill-muted text-[9px]">{z.code}</text>);
          return { x: acc.x + w, out: acc.out };
        },
        { x: g.quayX, out: [] },
      ).out}

      {/* legend */}
      <g transform={`translate(${g.quayX}, ${VIEW.height - 22})`} className="text-[10px]">
        <rect width={12} height={8} y={-8} className="fill-navy-700" />
        <text x={16} className="fill-muted">vessel (bar = moves done)</text>
        <rect x={170} width={12} height={8} y={-8} className="fill-accent-600" />
        <text x={186} className="fill-muted">crane working / berth occupied</text>
        <rect x={380} width={12} height={8} y={-8} className="fill-danger" />
        <text x={396} className="fill-muted">crane down / berth closed</text>
        <text x={570} className="fill-muted">Schematic layout, synthetic data, simulated time</text>
      </g>
    </svg>
  );
}

function Hull({ x, y, width, waiting = false, blocked = false }: {
  x: number; y: number; width: number; waiting?: boolean; blocked?: boolean;
}) {
  const h = 20;
  const bow = Math.min(12, width / 4);
  const d = `M${x},${y} H${x + width - bow} L${x + width},${y + h / 2} L${x + width - bow},${y + h} H${x} Z`;
  const cls = blocked ? "fill-warn" : waiting ? "fill-navy-600" : "fill-navy-700";
  return <path d={d} className={`${cls} stroke-panel`} strokeWidth={1} />;
}

function Crane({ x, y, phase }: { x: number; y: number; phase: string }) {
  const cls = phase === "DOWN" ? "stroke-danger" : phase === "WORKING" ? "stroke-accent-600" : "stroke-muted";
  return (
    <g className={cls} strokeWidth={2.5} fill="none" strokeLinecap="round">
      <path d={`M${x - 8},${y + 24} L${x - 5},${y} L${x + 5},${y} L${x + 8},${y + 24}`} />
      <path d={`M${x - 12},${y} L${x + 14},${y}`} />
      {phase === "DOWN" && <path d={`M${x - 6},${y + 6} L${x + 6},${y + 18} M${x + 6},${y + 6} L${x - 6},${y + 18}`} />}
    </g>
  );
}
