import type { KPI } from "../../types/simulation";

/** Tiles shown on the overview, in reading order. Labels are sentence case. */
export const OVERVIEW_KPIS: { metric: string; label: string }[] = [
  { metric: "avg_waiting_time_h", label: "Average waiting time" },
  { metric: "avg_turnaround_time_h", label: "Average turnaround time" },
  { metric: "berth_occupancy_rate_pct", label: "Berth occupancy" },
  { metric: "crane_utilization_pct", label: "Crane utilization" },
  { metric: "yard_occupancy_avg_pct", label: "Average yard occupancy" },
  { metric: "throughput_moves", label: "Throughput" },
  { metric: "congestion_duration_h", label: "Congestion duration" },
  { metric: "vessels_completed", label: "Vessels completed" },
];

const compact = new Intl.NumberFormat("en-US", { notation: "compact", maximumFractionDigits: 1 });
const fixed = new Intl.NumberFormat("en-US", { maximumFractionDigits: 1 });

export function formatKpi(kpi: KPI): { text: string; unit: string } {
  if (kpi.value === null) return { text: "—", unit: "" };
  const unit = kpi.unit === "%" ? "%" : kpi.unit === "h" ? " h" : ` ${kpi.unit}`;
  const text = Math.abs(kpi.value) >= 10_000 ? compact.format(kpi.value) : fixed.format(kpi.value);
  return { text, unit };
}

/**
 * KPI instrument row: one panel divided into readouts (not a card per number). Values use text
 * tokens only; an undefined KPI shows "—" and the engine's reason instead of a fabricated 0.
 * Percent readouts carry a thin gauge of the value itself (0–100 %).
 */
export function KpiTiles({ kpis }: { kpis: KPI[] }) {
  const byMetric = new Map(kpis.map((k) => [k.metric, k]));
  return (
    <ul
      className="grid grid-cols-2 overflow-hidden rounded-md border border-line bg-line [gap:1px] md:grid-cols-4"
      aria-label="Key performance indicators"
    >
      {OVERVIEW_KPIS.map(({ metric, label }, i) => {
        const kpi = byMetric.get(metric);
        const { text, unit } = kpi ? formatKpi(kpi) : { text: "—", unit: "" };
        const reason =
          kpi?.value === null ? String(kpi.details?.reason ?? "Not defined for this run") : undefined;
        const formula = kpi?.details?.formula ? String(kpi.details.formula) : undefined;
        const pct = kpi?.unit === "%" && kpi.value !== null ? Math.max(0, Math.min(100, kpi.value)) : null;
        return (
          <li
            key={metric}
            className="animate-rise bg-panel px-4 pb-3.5 pt-3"
            style={{ animationDelay: `${i * 45}ms` }}
            title={formula}
          >
            <p className="text-xs font-medium text-muted">{label}</p>
            <p className="mt-1.5 font-display text-stat font-semibold tracking-tight text-navy-950 tabular-nums">
              {text}
              {unit && <span className="ml-1 font-sans text-sm font-medium text-muted">{unit.trim()}</span>}
            </p>
            {pct !== null && (
              <span className="mt-2 block h-1 overflow-hidden rounded-full bg-navy-100" aria-hidden="true">
                <span className="block h-full rounded-full bg-navy-700" style={{ width: `${pct}%` }} />
              </span>
            )}
            {reason && <p className="mt-1 text-xs text-muted">{reason}</p>}
          </li>
        );
      })}
    </ul>
  );
}
