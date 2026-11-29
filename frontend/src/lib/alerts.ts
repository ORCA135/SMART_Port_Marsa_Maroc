/**
 * Rule-based congestion / bottleneck alerts derived from the KPIs of ONE stored run.
 * Nothing here invents a value: each alert quotes the KPI it was computed from. The thresholds
 * are presentation rules (documented in docs/architecture/frontend.md), not model outputs; the
 * waiting thresholds reuse the risk-class boundaries of the ML labels (1 h / 12 h).
 */
import type { KPI } from "../types/simulation";

export type AlertLevel = "danger" | "warn";

export interface Alert {
  id: string;
  level: AlertLevel;
  title: string;
  explanation: string;
}

export const ALERT_THRESHOLDS = {
  waitingWarnH: 1,
  waitingDangerH: 12,
  berthOccupancyPct: 85,
  craneUtilizationPct: 85,
  yardPeakWarnPct: 90,
  yardPeakDangerPct: 100,
  congestionShare: 0.25,
} as const;

const T = ALERT_THRESHOLDS;

export function kpiMap(kpis: KPI[]): Map<string, number> {
  const m = new Map<string, number>();
  for (const k of kpis) if (k.value !== null) m.set(k.metric, k.value);
  return m;
}

export function deriveAlerts(kpis: KPI[]): Alert[] {
  const k = kpiMap(kpis);
  const out: Alert[] = [];
  const wait = k.get("avg_waiting_time_h");
  if (wait !== undefined && wait >= T.waitingWarnH) {
    out.push({
      id: "waiting",
      level: wait >= T.waitingDangerH ? "danger" : "warn",
      title: `Average waiting ${wait.toFixed(1)} h`,
      explanation: `Vessels waited ${wait.toFixed(2)} h on average before berthing (max ${(k.get("max_waiting_time_h") ?? Number.NaN).toFixed(1)} h, ${k.get("waiting_vessel_count") ?? "?"} vessels waited). Thresholds: ${T.waitingWarnH} h / ${T.waitingDangerH} h.`,
    });
  }
  const berth = k.get("berth_occupancy_rate_pct");
  if (berth !== undefined && berth >= T.berthOccupancyPct) {
    out.push({
      id: "berth",
      level: "warn",
      title: "Berths are the bottleneck",
      explanation: `Berth occupancy ${berth.toFixed(1)}% ≥ ${T.berthOccupancyPct}%: little spare quay time, so arrivals queue.`,
    });
  }
  const crane = k.get("crane_utilization_pct");
  if (crane !== undefined && crane >= T.craneUtilizationPct) {
    out.push({
      id: "crane",
      level: "warn",
      title: "Cranes are heavily loaded",
      explanation: `Crane utilization ${crane.toFixed(1)}% of available time ≥ ${T.craneUtilizationPct}%: vessels may get fewer cranes than desired.`,
    });
  }
  const yardPeak = k.get("yard_occupancy_peak_pct");
  if (yardPeak !== undefined && yardPeak >= T.yardPeakWarnPct) {
    out.push({
      id: "yard",
      level: yardPeak >= T.yardPeakDangerPct ? "danger" : "warn",
      title: `Yard peak ${yardPeak.toFixed(1)}%`,
      explanation: `Peak yard occupancy reached ${yardPeak.toFixed(1)}% of capacity (threshold ${T.yardPeakWarnPct}%).`,
    });
  }
  const blocking = k.get("yard_blocking_time_h");
  if (blocking !== undefined && blocking > 0) {
    out.push({
      id: "blocking",
      level: "danger",
      title: "Yard blocked discharge",
      explanation: `Handling was blocked ${blocking.toFixed(2)} h because the yard was full.`,
    });
  }
  const cong = k.get("congestion_duration_h");
  const window = k.get("observation_window_h");
  if (cong !== undefined && window && cong / window >= T.congestionShare) {
    out.push({
      id: "congestion",
      level: "warn",
      title: "Persistent queue",
      explanation: `A queue existed ${cong.toFixed(1)} h, i.e. ${((100 * cong) / window).toFixed(0)}% of the ${window.toFixed(0)} h window (threshold ${100 * T.congestionShare}%).`,
    });
  }
  const left = k.get("vessels_in_system_at_end");
  if (left !== undefined && left > 0) {
    out.push({
      id: "backlog",
      level: "warn",
      title: `${left} vessel(s) still in the terminal at the end`,
      explanation: "Their waiting / turnaround are not complete; averages over completed vessels understate the load.",
    });
  }
  return out;
}
