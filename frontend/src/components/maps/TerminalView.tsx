import type { ReactElement } from "react";
import type { TwinLayout, TwinState, VesselTwin } from "../../types/digitalTwin";
import { VIEW, terminalGeometry, vesselStatusLabel } from "./terminalGeometry";

/** Short status for hulls too narrow for the full label (the full one is in the state table). */
function shortStatus(v: VesselTwin): string {
  if (v.blocked_by_yard) return "blocked";
  if (v.waiting_for_exports) return "exports";
  if (v.phase === "MOORED" && v.cranes.length === 0) return "no crane";
  if (v.phase === "HANDLING" && v.moves_total > 0) return `${Math.round((100 * v.moves_done) / v.moves_total)}%`;
  return v.phase.toLowerCase();
}

function hullLabel(v: VesselTwin, width: number): string {
  if (width >= 150) return `${v.visit_code} · ${vesselStatusLabel(v)}`;
  if (width >= 92) return `${v.visit_code} · ${shortStatus(v)}`;
  return `${v.visit_code.replace("VIS-", "")} ${shortStatus(v)}`;
}

/**
 * Schematic 2D terminal (SVG). Purely presentational: it renders a twin state and never
 * computes simulation logic. Not a survey-accurate map. Every status has a text label.
 * The quay carries a chainage scale (minor tick 50 m, major tick 100 m) drawn from the layout.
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
  const chainage: { x: number; major: boolean }[] = [];
  for (let m = 0; m <= layout.quay_length_m + 1e-9; m += 50) {
    chainage.push({ x: g.quayX + m * g.scale, major: m % 100 === 0 });
  }

  return (
    <svg
      viewBox={`0 0 ${VIEW.width} ${VIEW.height}`}
      className="h-auto w-full min-w-[720px] font-display"
      role="img"
      aria-labelledby="twin-title twin-desc"
    >
      <title id="twin-title">Schematic terminal view</title>
      <desc id="twin-desc">{description}</desc>

      {/* water, with a faint swell texture */}
      <defs>
        <pattern id="swell" width="28" height="10" patternUnits="userSpaceOnUse">
          <path d="M0 6 q7 -4 14 0 t14 0" fill="none" className="stroke-navy-200" strokeWidth={0.8} opacity={0.55} />
        </pattern>
      </defs>
      <rect x={0} y={0} width={VIEW.width} height={VIEW.quayY} className="fill-navy-100" />
      <rect x={0} y={0} width={VIEW.width} height={VIEW.quayY} fill="url(#swell)" />
      <text x={g.quayX} y={VIEW.anchorageY + 8} className="fill-navy-800 text-[14px] font-semibold">
        Anchorage, waiting for a berth ({s.queue_length})
        {hiddenQueue > 0 ? ` (+${hiddenQueue} not drawn)` : ""}
      </text>
      <line x1={g.quayX} x2={g.quayX + g.quayWidth} y1={VIEW.anchorageY + 66} y2={VIEW.anchorageY + 66}
            className="stroke-navy-300" strokeDasharray="4 5" />

      {g.anchorage.map((h) => (
        <g key={h.vessel.visit_code}>
          <Hull x={h.x} y={h.y} width={h.width} waiting />
          <text x={h.x + h.width / 2} y={h.y + 35} textAnchor="middle" className="fill-navy-900 text-[12px] font-medium">
            {h.vessel.visit_code.replace("VIS-", "")} · P{h.vessel.priority}
          </text>
        </g>
      ))}

      {/* crane park */}
      <rect x={g.parkX} y={VIEW.craneY - 66} width={VIEW.width - g.parkX - VIEW.margin} height={152}
            rx={8} className="fill-panel stroke-line" />
      <text x={g.parkX + 10} y={VIEW.craneY - 48} className="fill-muted text-[12px] font-semibold">
        Cranes not assigned
      </text>

      {/* berthed vessels */}
      {g.berthed.map((h) => (
        <g key={h.vessel.visit_code}>
          <Hull x={h.x} y={h.y} width={h.width} blocked={h.vessel.blocked_by_yard} />
          <text x={h.x + 6} y={h.y + 15.5} className="fill-white text-[13px] font-semibold">
            {hullLabel(h.vessel, h.width)}
          </text>
          <rect x={h.x} y={h.y + 25} width={h.width} height={4} rx={2} className="fill-navy-200" />
          <rect
            x={h.x}
            y={h.y + 25}
            width={h.vessel.moves_total ? (h.width * h.vessel.moves_done) / h.vessel.moves_total : 0}
            height={4}
            rx={2}
            className="fill-accent-500"
          />
        </g>
      ))}

      {/* cranes */}
      {g.cranes.map((c) => (
        <g key={c.code}>
          <Crane x={c.x} y={c.y} phase={c.phase} />
          <text x={c.x} y={c.y - 6} textAnchor="middle"
                className={`text-[12px] ${c.phase === "DOWN" ? "fill-danger font-semibold" : "fill-navy-800 font-medium"}`}>
            {c.code}
            {c.phase === "DOWN" ? " DOWN" : ""}
          </text>
        </g>
      ))}

      {/* quay, berths and the chainage scale (the platform's quay rule, here with real distances) */}
      <rect x={g.quayX} y={VIEW.quayY} width={g.quayWidth} height={9} className="fill-navy-800" />
      {chainage.map((c, i) => (
        <line key={i} x1={c.x} x2={c.x} y1={VIEW.quayY + 9} y2={VIEW.quayY + (c.major ? 16 : 13)}
              className="stroke-navy-800" strokeWidth={c.major ? 1.5 : 1} />
      ))}
      <text x={g.quayX + g.quayWidth} y={VIEW.quayY + 28} textAnchor="end" className="fill-muted text-[12px]">
        Quay {layout.quay_length_m.toLocaleString("en-US")} m, tick 50 m
      </text>
      {g.berths.map((b) => (
        <g key={b.code}>
          <rect x={b.x} y={VIEW.quayY - 4} width={b.width} height={4}
                className={b.closed ? "fill-danger" : b.occupant ? "fill-accent-600" : "fill-navy-300"} />
          <text x={b.x + 4} y={VIEW.berthLabelY + 8} className="fill-navy-950 text-[14px] font-semibold">
            {b.code}
          </text>
          <text x={b.x + 4} y={VIEW.berthLabelY + 24} className={`text-[12px] ${b.closed ? "fill-danger font-semibold" : "fill-muted"}`}>
            {b.closed ? "CLOSED" : b.occupant ? "occupied" : "free"}
          </text>
        </g>
      ))}

      {/* yard (aggregate) */}
      <text x={g.quayX} y={VIEW.yardY - 9} className="fill-navy-950 text-[13px] font-semibold">
        Container yard (aggregate): {s.yard_occupancy.toLocaleString("en-US")} /{" "}
        {s.yard_capacity.toLocaleString("en-US")} ({(100 * ratio).toFixed(1)}%)
        {s.vessels_blocked_by_yard ? `, ${s.vessels_blocked_by_yard} vessel(s) blocked` : ""}
      </text>
      <rect x={g.quayX} y={VIEW.yardY} width={g.quayWidth} height={VIEW.yardHeight} rx={4}
            className="fill-navy-50 stroke-line" />
      <rect x={g.quayX} y={VIEW.yardY} width={yardFill} height={VIEW.yardHeight} rx={4}
            className={ratio >= 0.9 ? "fill-warn" : "fill-navy-600"} opacity={0.88} />
      {layout.yard.zones.reduce<{ x: number; out: ReactElement[] }>(
        (acc, z, i) => {
          const w = (z.capacity / Math.max(1, layout.yard.capacity)) * g.quayWidth;
          if (i > 0) {
            acc.out.push(<line key={z.code} x1={acc.x} x2={acc.x} y1={VIEW.yardY} y2={VIEW.yardY + VIEW.yardHeight}
                               className="stroke-panel" strokeWidth={2} />);
          }
          acc.out.push(<text key={`${z.code}-l`} x={acc.x + 6} y={VIEW.yardY + VIEW.yardHeight + 15}
                             className="fill-muted text-[12px]">{z.code}</text>);
          return { x: acc.x + w, out: acc.out };
        },
        { x: g.quayX, out: [] },
      ).out}

      {/* legend */}
      <g transform={`translate(${g.quayX}, ${VIEW.height - 14})`} className="text-[12px]">
        <rect width={14} height={8} y={-9} rx={1.5} className="fill-navy-700" />
        <text x={19} className="fill-muted">vessel (bar = moves done)</text>
        <rect x={190} width={14} height={8} y={-9} rx={1.5} className="fill-accent-600" />
        <text x={209} className="fill-muted">crane working / berth occupied</text>
        <rect x={418} width={14} height={8} y={-9} rx={1.5} className="fill-danger" />
        <text x={437} className="fill-muted">crane down / berth closed</text>
        <text x={g.quayWidth + VIEW.parkWidth} textAnchor="end" className="fill-muted">Schematic layout, synthetic data, simulated time</text>
      </g>
    </svg>
  );
}

function Hull({ x, y, width, waiting = false, blocked = false }: {
  x: number; y: number; width: number; waiting?: boolean; blocked?: boolean;
}) {
  const h = 22;
  const bow = Math.min(13, width / 4);
  const d = `M${x},${y} H${x + width - bow} Q${x + width},${y + h / 2} ${x + width - bow},${y + h} H${x + 2} Q${x},${y + h} ${x},${y + h - 2} Z`;
  const cls = blocked ? "fill-warn" : waiting ? "fill-navy-600" : "fill-navy-800";
  return <path d={d} className={`${cls} stroke-panel`} strokeWidth={1} />;
}

function Crane({ x, y, phase }: { x: number; y: number; phase: string }) {
  const cls = phase === "DOWN" ? "stroke-danger" : phase === "WORKING" ? "stroke-accent-600" : "stroke-steel-400";
  return (
    <g className={cls} strokeWidth={2.5} fill="none" strokeLinecap="round" strokeLinejoin="round">
      <path d={`M${x - 8},${y + 26} L${x - 5},${y} L${x + 5},${y} L${x + 8},${y + 26}`} />
      <path d={`M${x - 13},${y} L${x + 15},${y}`} />
      {phase === "DOWN" && <path d={`M${x - 6},${y + 7} L${x + 6},${y + 19} M${x + 6},${y + 7} L${x - 6},${y + 19}`} />}
    </g>
  );
}
