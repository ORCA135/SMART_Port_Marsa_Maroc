import { screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { HEALTH, dataset, mockApi, page } from "../../test/mockApi";
import { renderApp } from "../../test/renderApp";

const run = (id: number, seed: number, wait: number) => ({
  id, dataset_id: 1, status: "COMPLETED", strategy: "FIFO", random_seed: seed, replication_index: 0, model_version: "des/1",
  started_at: null, finished_at: "2026-11-28T10:00:00Z", error_message: null, created_at: "2026-11-28T10:00:00Z",
  configuration: { seed, productivity_multiplier: 1 }, summary: {},
  kpis: [
    { metric: "avg_waiting_time_h", value: wait, unit: "h", details: null },
    { metric: "berth_occupancy_rate_pct", value: 90, unit: "%", details: null },
    { metric: "yard_blocking_time_h", value: null, unit: "h", details: null },
  ],
});  // prettier-ignore

describe("Performance Analytics", () => {
  it("compares stored runs, pools replications and explains bottlenecks", async () => {
    const runs = [run(2, 2, 3), run(1, 1, 1)];
    mockApi([
      ["GET", /\/health/, HEALTH],
      ["GET", /\/datasets\?/, page([dataset(1)])],
      ["GET", /\/simulations\?dataset_id=1&status=COMPLETED/, page(runs)],
      ["GET", /\/simulations\/1\/timeseries/, { run_id: 1, bucket_h: 24, yard_capacity: 100, note: "recomputed", rows: [] }],
      ["GET", /\/simulations\/2\/timeseries/, { run_id: 2, bucket_h: 24, yard_capacity: 100, note: "recomputed", rows: [] }],
      ["GET", /\/simulations\/1$/, runs[1]],
      ["GET", /\/simulations\/2$/, runs[0]],
    ]);
    renderApp("/analytics");
    const table = await screen.findByRole("table", { name: "KPI comparison" });
    const waitRow = within(table).getByRole("row", { name: /avg waiting time \(h\)/ });
    expect(waitRow).toHaveTextContent("3");
    expect(waitRow).toHaveTextContent("1");
    // undefined KPI is a dash, not 0
    expect(within(within(table).getByRole("row", { name: /yard blocking time \(h\)/ })).getAllByText("—")).toHaveLength(2);
    // same configuration except the seed -> one group, n = 2: mean 2, t(1) = 12.706 -> [-10.71, 14.71]
    const groups = screen.getByRole("table", { name: "Replication groups" });
    expect(within(groups).getByText("2 [-10.71, 14.71]")).toBeInTheDocument();
    expect(screen.getAllByText("Berths are the bottleneck")).toHaveLength(2);
    expect(screen.getByRole("button", { name: "Export CSV" })).toBeInTheDocument();
  });

  it("asks for simulations when none exist", async () => {
    mockApi([
      ["GET", /\/health/, HEALTH],
      ["GET", /\/datasets\?/, page([dataset(1)])],
      ["GET", /\/simulations\?/, page([])],
    ]);
    renderApp("/analytics");
    expect(await screen.findByText("No completed run")).toBeInTheDocument();
  });
});
