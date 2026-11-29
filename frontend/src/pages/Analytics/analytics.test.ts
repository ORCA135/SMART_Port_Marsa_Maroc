import { describe, expect, it } from "vitest";
import type { SimulationRunDetail } from "../../types/simulation";
import { distinguishingKeys, groupKey, kpiLabel, toCsv } from "./AnalyticsPage";

const run = (id: number, seed: number, cfg: Record<string, unknown>, strategy = "FIFO") =>
  ({ id, dataset_id: 1, strategy, random_seed: seed, configuration: { seed, ...cfg }, kpis: [] }) as unknown as SimulationRunDetail;

describe("analytics helpers", () => {
  it("groups runs that differ only by their seed", () => {
    const a = run(1, 1, { productivity_multiplier: 1, yard: { a: 1 } });
    const b = run(2, 2, { productivity_multiplier: 1, yard: { a: 1 } });
    const c = run(3, 1, { productivity_multiplier: 0.8, yard: { a: 1 } });
    const d = run(4, 1, { productivity_multiplier: 1, yard: { a: 2 } });
    expect(groupKey(a)).toBe(groupKey(b));
    expect(groupKey(a)).not.toBe(groupKey(c));
    expect(groupKey(a)).not.toBe(groupKey(d)); // nested parameters count
    expect(groupKey(a)).not.toBe(groupKey(run(5, 1, { productivity_multiplier: 1, yard: { a: 1 } }, "PRIORITY")));
  });

  it("writes RFC 4180 CSV with empty cells for missing values", () => {
    expect(toCsv([["metric", "value"], ["a,b", null], ['say "hi"', 1.5]])).toBe('metric,value\n"a,b",\n"say ""hi""",1.5');
  });
});

describe("scenario labelling", () => {
  it("names KPIs without their unit suffix", () => {
    expect(kpiLabel("avg_waiting_time_h")).toBe("avg waiting time");
    expect(kpiLabel("berth_occupancy_rate_pct")).toBe("berth occupancy rate");
    expect(kpiLabel("throughput_moves")).toBe("throughput moves");
  });

  it("lists only the parameters that differ between scenarios, never the seed", () => {
    expect(distinguishingKeys([
      { seed: 1, failure_mtbf_h: null, arrival_mode: "actual" },
      { seed: 2, failure_mtbf_h: 50, arrival_mode: "actual" },
    ])).toEqual(["failure_mtbf_h"]);
    expect(distinguishingKeys([{ seed: 1, a: 1 }])).toEqual([]);
    // an OPTIMIZED run is labelled by its plan source, never by the full plan
    expect(distinguishingKeys([
      { seed: 1, plan: null, plan_source: null },
      { seed: 1, plan: [{ visit_code: "VIS-0001" }], plan_source: "optimization_run:9 (INTEGRATED)" },
    ])).toEqual(["plan_source"]);
  });
});
