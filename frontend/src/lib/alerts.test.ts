import { describe, expect, it } from "vitest";
import type { KPI } from "../types/simulation";
import { ALERT_THRESHOLDS, deriveAlerts } from "./alerts";

const k = (metric: string, value: number | null): KPI => ({ metric, value, unit: "", details: null });

describe("rule-based alerts", () => {
  it("triggers nothing on a calm run", () => {
    expect(deriveAlerts([k("avg_waiting_time_h", 0.2), k("berth_occupancy_rate_pct", 40), k("yard_blocking_time_h", 0)])).toEqual([]);
  });

  it("grades waiting with the ML risk-class boundaries", () => {
    expect(deriveAlerts([k("avg_waiting_time_h", 3)])[0]).toMatchObject({ id: "waiting", level: "warn" });
    expect(deriveAlerts([k("avg_waiting_time_h", ALERT_THRESHOLDS.waitingDangerH)])[0]).toMatchObject({ level: "danger" });
  });

  it("quotes the KPI values it was derived from", () => {
    const alerts = deriveAlerts([
      k("berth_occupancy_rate_pct", 91.24), k("yard_blocking_time_h", 2.5),
      k("congestion_duration_h", 300), k("observation_window_h", 720), k("vessels_in_system_at_end", 2),
    ]);
    expect(alerts.map((a) => a.id)).toEqual(["berth", "blocking", "congestion", "backlog"]);
    expect(alerts[0]!.explanation).toContain("91.2%");
    expect(alerts[1]!.explanation).toContain("2.50 h");
    expect(alerts[2]!.explanation).toContain("42%");
  });

  it("ignores undefined KPIs instead of treating them as zero", () => {
    expect(deriveAlerts([k("avg_waiting_time_h", null), k("congestion_duration_h", 100), k("observation_window_h", null)])).toEqual([]);
  });
});
