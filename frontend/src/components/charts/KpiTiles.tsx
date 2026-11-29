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
 * KPI row of stat tiles. Values use text tokens only (no series colour); an undefined
 * KPI shows "—" and exposes the engine's reason instead of a fabricated 0.
 */
export function KpiTiles({ kpis }: { kpis: KPI[] }) {
  const byMetric = new Map(kpis.map((k) => [k.metric, k]));
  return (
    <ul className="grid grid-cols-2 gap-3 md:grid-cols-4" aria-label="Key performance indicators">
      {OVERVIEW_KPIS.map(({ metric, label }) => {
        const kpi = byMetric.get(metric);
        const { text, unit } = kpi ? formatKpi(kpi) : { text: "—", unit: "" };
        const reason =
          kpi?.value === null ? String(kpi.details?.reason ?? "Not defined for this run") : undefined;
        const formula = kpi?.details?.formula ? String(kpi.details.formula) : undefined;
        return (
          <li key={metric} className="rounded-md border border-line px-4 py-3" title={formula}>
            <p className="text-xs text-muted">{label}</p>
            <p className="mt-1 text-xl font-semibold text-ink tabular-nums">
              {text}
              {unit && <span className="ml-0.5 text-sm font-medium text-muted">{unit.trim()}</span>}
            </p>
            {reason && <p className="mt-0.5 text-[11px] text-muted">{reason}</p>}
          </li>
        );
      })}
    </ul>
  );
}
