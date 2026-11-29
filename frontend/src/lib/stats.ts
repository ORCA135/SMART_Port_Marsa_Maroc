/**
 * Small statistics helpers for replicated simulation runs.
 * 95% confidence intervals use Student's t (two-sided) with n-1 degrees of freedom.
 * They are only meaningful for runs that differ by their random seed alone.
 */

// two-sided 97.5% quantiles of Student's t for df = 1..30
const T975 = [
  12.706, 4.303, 3.182, 2.776, 2.571, 2.447, 2.365, 2.306, 2.262, 2.228, 2.201, 2.179, 2.16, 2.145,
  2.131, 2.12, 2.11, 2.101, 2.093, 2.086, 2.08, 2.074, 2.069, 2.064, 2.06, 2.056, 2.052, 2.048, 2.045, 2.042,
];

export function tCritical95(df: number): number {
  if (df < 1) return Number.NaN;
  if (df <= 30) return T975[df - 1] as number;
  if (df <= 60) return 2.0;
  if (df <= 120) return 1.98;
  return 1.96;
}

export function mean(values: number[]): number {
  return values.reduce((a, b) => a + b, 0) / values.length;
}

/** Sample standard deviation (n - 1). */
export function sd(values: number[]): number {
  if (values.length < 2) return Number.NaN;
  const m = mean(values);
  return Math.sqrt(values.reduce((acc, v) => acc + (v - m) ** 2, 0) / (values.length - 1));
}

export interface Summary {
  n: number;
  mean: number;
  sd: number | null;
  low: number | null;
  high: number | null;
  min: number;
  max: number;
}

/** Mean, standard deviation and 95% t-interval (null when n < 2). */
export function summarize(values: number[]): Summary | null {
  const v = values.filter((x) => Number.isFinite(x));
  if (v.length === 0) return null;
  const m = mean(v);
  if (v.length < 2) return { n: 1, mean: m, sd: null, low: null, high: null, min: m, max: m };
  const s = sd(v);
  const half = (tCritical95(v.length - 1) * s) / Math.sqrt(v.length);
  return { n: v.length, mean: m, sd: s, low: m - half, high: m + half, min: Math.min(...v), max: Math.max(...v) };
}

/** Paired differences b - a (common random numbers: same seeds). */
export function pairedDifference(a: number[], b: number[]): Summary | null {
  if (a.length !== b.length) throw new Error("paired samples must have the same length");
  return summarize(a.map((x, i) => (b[i] as number) - x));
}

export function fmt(value: number | null | undefined, digits = 2): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "—";
  return value.toLocaleString("en-US", { maximumFractionDigits: digits, minimumFractionDigits: 0 });
}
