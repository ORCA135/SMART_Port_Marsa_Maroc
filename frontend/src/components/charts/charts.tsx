import { useState } from "react";
import { CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { fmt } from "../../lib/stats";

/**
 * Categorical slots 1-3 of the dataviz reference palette, validated for this light surface:
 * all-pairs CVD ΔE ≥ 12.6, normal-vision ΔE ≥ 23.0. Slots 2-3 are below 3:1 contrast, so the
 * relief rule applies: legends with text labels and a table view are always provided.
 */
export const SERIES_COLORS = ["#257de0", "#f47230", "#00b894"] as const;

export interface SeriesDef {
  key: string;
  label: string;
}

/** Line chart over simulated time: one y-axis, ≤ 3 series, a hover tooltip and a table view. */
export function TimeChart({ title, data, xKey, xLabel, series, unit }: {
  title: string;
  data: Record<string, number | null>[];
  xKey: string;
  xLabel: string;
  series: SeriesDef[];
  unit: string;
}) {
  const [table, setTable] = useState(false);
  if (series.length > 3) throw new Error("TimeChart supports at most 3 series (palette cap)");
  return (
    <figure>
      <figcaption className="mb-2 flex items-center justify-between gap-3 text-xs">
        <span className="font-semibold text-navy-900">{title}</span>
        <button type="button" className="shrink-0 rounded-md border border-line px-2 py-0.5 font-medium text-navy-800 hover:border-navy-300 hover:bg-navy-50" onClick={() => setTable((v) => !v)}>
          {table ? "Show chart" : "Show table"}
        </button>
      </figcaption>
      {table ? (
        <div className="relative max-h-64 overflow-auto rounded-md border border-line">
          <table className="w-full text-xs">
            <caption className="sr-only">{title}</caption>
            <thead className="sticky top-0 bg-navy-50"><tr className="border-b border-line text-left text-navy-800"><th scope="col" className="px-2 py-1.5 font-semibold">{xLabel}</th>
              {series.map((s) => <th key={s.key} scope="col" className="px-2 py-1.5 text-right font-semibold">{s.label} ({unit})</th>)}</tr></thead>
            <tbody>{data.map((row, i) => (
              <tr key={i} className="border-b border-line/60 last:border-0"><td className="px-2 py-1">{fmt(row[xKey] as number, 1)}</td>
                {series.map((s) => <td key={s.key} className="px-2 py-1 text-right tabular-nums">{fmt(row[s.key] as number, 2)}</td>)}</tr>
            ))}</tbody>
          </table>
        </div>
      ) : (
        <div className="h-56 w-full" role="img" aria-label={`${title}. Use "Show table" for the values.`}>
          <ResponsiveContainer width="100%" height="100%">
            <LineChart data={data} margin={{ top: 8, right: 16, bottom: 18, left: 4 }}>
              <CartesianGrid stroke="var(--color-navy-100)" vertical={false} />
              <XAxis dataKey={xKey} tick={{ fontSize: 12, fill: "var(--color-muted)" }} stroke="var(--color-navy-800)" tickLine={{ stroke: "var(--color-navy-800)" }} tickFormatter={(v) => fmt(Number(v), 1)}
                     label={{ value: xLabel, position: "insideBottom", offset: -8, fontSize: 12, fill: "var(--color-muted)" }} />
              <YAxis tick={{ fontSize: 12, fill: "var(--color-muted)" }} axisLine={false} tickLine={false} width={48}
                     label={{ value: unit, angle: -90, position: "insideLeft", fontSize: 12, fill: "var(--color-muted)" }} />
              <Tooltip formatter={(v) => fmt(Number(v), 2)} labelFormatter={(l) => `${xLabel} ${fmt(Number(l), 1)}`}
                       cursor={{ stroke: "var(--color-navy-300)", strokeDasharray: "3 3" }}
                       contentStyle={{ fontSize: 13, fontFamily: "var(--font-sans)", borderColor: "var(--color-line)", borderRadius: 8, boxShadow: "var(--shadow-raised)" }}
                       labelStyle={{ color: "var(--color-navy-900)", fontWeight: 600 }} />
              {series.length > 1 && <Legend verticalAlign="top" height={26} iconType="plainline" wrapperStyle={{ fontSize: 13, color: "var(--color-ink)" }} />}
              {series.map((s, i) => (
                <Line key={s.key} type="linear" dataKey={s.key} name={s.label} stroke={SERIES_COLORS[i]} strokeWidth={2}
                      dot={false} activeDot={{ r: 4, strokeWidth: 2, stroke: "var(--color-panel)" }} isAnimationActive={false} connectNulls />
              ))}
            </LineChart>
          </ResponsiveContainer>
        </div>
      )}
    </figure>
  );
}

/** Meter list (name, bar, value per row) for ranked values such as feature importances. */
export function MeterList({ title, rows, unit = "" }: { title: string; rows: { label: string; value: number }[]; unit?: string }) {
  const max = Math.max(...rows.map((r) => Math.abs(r.value)), 1e-12);
  return (
    <figure>
      <figcaption className="mb-2.5 text-xs font-semibold text-navy-900">{title}</figcaption>
      <ul className="space-y-1.5" aria-label={title}>
        {rows.map((r) => (
          <li key={r.label} className="grid grid-cols-[minmax(0,11rem)_1fr_4.5rem] items-center gap-2 text-xs">
            <span className="truncate text-ink" title={r.label}>{r.label}</span>
            <span className="h-1.5 rounded-full bg-navy-100" aria-hidden="true">
              <span className="block h-1.5 rounded-full" style={{ width: `${(100 * Math.max(0, r.value)) / max}%`, background: SERIES_COLORS[0] }} />
            </span>
            <span className="text-right tabular-nums text-ink">{fmt(r.value, 3)}{unit}</span>
          </li>
        ))}
      </ul>
    </figure>
  );
}
