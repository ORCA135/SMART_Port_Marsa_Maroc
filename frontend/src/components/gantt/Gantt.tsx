/** Lane-based Gantt chart (SVG). Pure presentation; time unit = simulated hours. */

export interface GanttItem {
  id: string;
  lane: string;
  start: number;
  end: number;
  inner?: [number, number]; // highlighted sub-interval (e.g. handling within the berth stay)
  label: string;
  tooltip: string;
  emphasis?: boolean;
}

export interface GanttProps {
  title: string;
  lanes: { id: string; label: string }[];
  items: GanttItem[];
  start?: number;
  end: number;
  closures?: { lane: string; start: number; end: number; label: string }[];
}

const MIN_W = 1000;
const PX_PER_HOUR = 4; // long horizons scroll horizontally instead of shrinking the bars
const LEFT = 70;
const LANE_H = 36;
const AXIS_H = 30;

export function ganttWidth(start: number, end: number): number {
  return Math.max(MIN_W, Math.ceil(LEFT + 10 + (end - start) * PX_PER_HOUR));
}

export function ganttScale(start: number, end: number, width = MIN_W - LEFT - 10) {
  const span = Math.max(end - start, 1e-9);
  return (t: number) => LEFT + ((Math.min(Math.max(t, start), end) - start) / span) * width;
}

/** Tick step in hours so that there are at most `maxTicks` ticks. */
export function tickStep(span: number, maxTicks = 12): number {
  for (const step of [1, 2, 6, 12, 24, 48, 72, 168, 336, 720]) if (span / step <= maxTicks) return step;
  return 1440;
}

export function Gantt({ title, lanes, items, start = 0, end, closures = [] }: GanttProps) {
  const W = ganttWidth(start, end);
  const x = ganttScale(start, end, W - LEFT - 10);
  const height = AXIS_H + lanes.length * LANE_H + 6;
  const laneY = new Map(lanes.map((l, i) => [l.id, AXIS_H + i * LANE_H]));
  const step = tickStep(end - start, Math.floor((W - LEFT) / 70));
  const ticks: number[] = [];
  for (let t = Math.ceil(start / step) * step; t <= end; t += step) ticks.push(t);

  return (
    <div className="relative overflow-x-auto rounded-md border border-line bg-panel" tabIndex={0} aria-label={`${title} (scrolls horizontally)`}>
    <svg viewBox={`0 0 ${W} ${height}`} width={W} height={height} className="max-w-none" role="img" aria-label={`${title}: ${items.length} bars over ${(end - start).toFixed(0)} simulated hours`}>
      <title>{title}</title>
      {/* time axis drawn as a quay rule: navy baseline, bollard ticks, light grid */}
      <line x1={LEFT} x2={W - 10} y1={AXIS_H - 3} y2={AXIS_H - 3} className="stroke-navy-800" strokeWidth={1} />
      {ticks.map((t) => (
        <g key={t}>
          <line x1={x(t)} x2={x(t)} y1={AXIS_H - 3} y2={height} className="stroke-line" strokeWidth={1} />
          <line x1={x(t)} x2={x(t)} y1={AXIS_H - 9} y2={AXIS_H - 3} className="stroke-navy-800" strokeWidth={1.5} />
          <text x={x(t)} y={AXIS_H - 13} textAnchor="middle" className="fill-muted text-[12px]">{t} h</text>
        </g>
      ))}
      {lanes.map((l, i) => (
        <g key={l.id}>
          {i % 2 === 1 && <rect x={LEFT} y={AXIS_H + i * LANE_H} width={W - LEFT - 10} height={LANE_H} className="fill-surface" />}
          <text x={LEFT - 8} y={AXIS_H + i * LANE_H + LANE_H / 2 + 4} textAnchor="end" className="fill-navy-900 text-[13px] font-semibold">{l.label}</text>
        </g>
      ))}
      {closures.map((c, i) => {
        const y = laneY.get(c.lane);
        if (y === undefined) return null;
        return (
          <rect key={`c${i}`} x={x(c.start)} y={y + 3} width={Math.max(2, x(c.end) - x(c.start))} height={LANE_H - 6}
                className="fill-danger-bg stroke-danger" strokeDasharray="3 2">
            <title>{c.label}</title>
          </rect>
        );
      })}
      {items.map((it) => {
        const y = laneY.get(it.lane);
        if (y === undefined) return null;
        const x0 = x(it.start);
        const w = Math.max(2, x(it.end) - x0);
        // the label sits on the dark (handling) part so it keeps white-on-navy contrast
        const lx = it.inner ? x(it.inner[0]) : x0;
        const lw = it.inner ? x(it.inner[1]) - x(it.inner[0]) : w;
        return (
          <g key={it.id} tabIndex={0} role="img" aria-label={it.tooltip} className="outline-none [&:focus-visible>rect]:stroke-accent-500 [&:hover>rect:first-of-type]:fill-navy-300">
            <title>{it.tooltip}</title>
            <rect x={x0} y={y + 5} width={w} height={LANE_H - 10} rx={3} className="fill-navy-200 stroke-panel" strokeWidth={2} />
            {it.inner && (
              <rect x={x(it.inner[0])} y={y + 5} width={Math.max(1, x(it.inner[1]) - x(it.inner[0]))} height={LANE_H - 10}
                    rx={3} className={it.emphasis ? "fill-accent-600" : "fill-navy-700"} />
            )}
            {lw > 40 && (
              <text x={lx + 5} y={y + LANE_H / 2 + 4.5} className="pointer-events-none fill-white text-[13px] font-semibold">{it.label}</text>
            )}
          </g>
        );
      })}
    </svg>
    </div>
  );
}
