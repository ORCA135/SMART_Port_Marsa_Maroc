import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { HEALTH, apiError, dataset, mockApi, page, type MockRequest } from "../../test/mockApi";
import { renderApp } from "../../test/renderApp";
import { toRequest } from "./SimulationPage";

/** Deterministic fake engine: waiting = seed (A) or seed + 1 (B, failure preset). */
function fakeRun(req: MockRequest) {
  const b = req.body as { seed: number; parameters: Record<string, unknown> };
  const wait = b.seed + (b.parameters.failure_mtbf_h ? 1 : 0);
  return {
    id: 100 + b.seed * 2 + (b.parameters.failure_mtbf_h ? 1 : 0), dataset_id: 1, status: "COMPLETED", strategy: "FIFO",
    random_seed: b.seed, replication_index: 0, model_version: "des/1", started_at: null, finished_at: null,
    error_message: null, created_at: "2026-11-28T10:00:00Z", configuration: {}, summary: {},
    kpis: [{ metric: "avg_waiting_time_h", value: wait, unit: "h", details: null }],
  };  // prettier-ignore
}

describe("Simulation & What-if Lab", () => {
  it("maps the scenario form to the API request without inventing defaults", () => {
    const base = { strategy: "FIFO", optimization_run_id: "", productivity_multiplier: "", failure_mtbf_h: "", initial_backlog_ratio: "", arrival_mode: "actual", allow_yard_overflow: false } as const;
    expect(toRequest(3, base, 7)).toEqual({ dataset_id: 3, strategy: "FIFO", seed: 7, parameters: { arrival_mode: "actual" } });
    expect(toRequest(3, { ...base, strategy: "PRIORITY", productivity_multiplier: 0.8, allow_yard_overflow: true }, 7).parameters)
      .toEqual({ arrival_mode: "actual", productivity_multiplier: 0.8, allow_yard_overflow: true });
    // the plan is referenced by id at the top level, never sent as parameters
    expect(toRequest(3, { ...base, strategy: "OPTIMIZED", optimization_run_id: 9 }, 7))
      .toEqual({ dataset_id: 3, strategy: "OPTIMIZED", seed: 7, parameters: { arrival_mode: "actual" }, optimization_run_id: 9 });
  });

  it("opens with the plan from the Optimization Center and runs FIFO against it", async () => {
    const plan = { id: 9, dataset_id: 1, method: "INTEGRATED", status: "COMPLETED", solver: "cp-sat", solver_status: "OPTIMAL", objective_value: 12.5, runtime_s: 1, algorithm_version: "x", error_message: null, created_at: "2026-11-28T10:00:00Z" };
    const { calls } = mockApi([
      ["GET", /\/health/, HEALTH],
      ["GET", /\/datasets\?/, page([dataset(1)])],
      ["GET", /\/optimizations\?/, page([plan])],
      ["POST", /\/simulations$/, fakeRun],
    ]);
    renderApp("/simulation?plan=9");
    const select = await screen.findByLabelText("Plan (optimization run)");
    await screen.findByRole("option", { name: /#9 INTEGRATED · OPTIMAL · Z 12.5 h/ });
    expect(select).toHaveValue("9");
    const reps = screen.getByLabelText("Replications");
    await userEvent.clear(reps);
    await userEvent.type(reps, "1");
    await userEvent.click(screen.getByRole("button", { name: "Run replications" }));
    await screen.findByRole("table", { name: "Replication results" });
    const posts = calls.filter((c) => c.method === "POST").map((c) => c.body as Record<string, unknown>);
    expect(posts.map((p) => [p.strategy, p.optimization_run_id])).toEqual([["FIFO", undefined], ["OPTIMIZED", 9]]);
  });

  it("does not run an optimized scenario without a plan", async () => {
    mockApi([["GET", /\/health/, HEALTH], ["GET", /\/datasets\?/, page([dataset(1)])], ["GET", /\/optimizations\?/, page([])]]);
    renderApp("/simulation");
    await userEvent.selectOptions(await screen.findByLabelText("Berth strategy", { selector: "#a-strategy" }), "OPTIMIZED");
    expect(await screen.findByRole("option", { name: /No plan yet/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Run replications" })).toBeDisabled();
  });

  it("runs paired replications with common seeds and reports t-intervals", async () => {
    const { calls } = mockApi([
      ["GET", /\/health/, HEALTH],
      ["GET", /\/datasets\?/, page([dataset(1)])],
      ["POST", /\/simulations$/, fakeRun],
    ]);
    renderApp("/simulation");
    const reps = await screen.findByLabelText("Replications");
    await userEvent.clear(reps);
    await userEvent.type(reps, "3");
    const seed = screen.getByLabelText("First seed");
    await userEvent.clear(seed);
    await userEvent.type(seed, "10");
    await userEvent.click(screen.getByRole("button", { name: "Run replications" }));

    const table = await screen.findByRole("table", { name: "Replication results" });
    const posts = calls.filter((c) => c.method === "POST").map((c) => c.body as { seed: number; parameters: Record<string, unknown> });
    expect(posts.map((p) => p.seed)).toEqual([10, 10, 11, 11, 12, 12]); // A and B share seeds
    expect(posts[1]!.parameters.failure_mtbf_h).toBe(50);
    const row = within(table).getByRole("row", { name: /Average waiting/ });
    // A = 10, 11, 12 -> mean 11, sd 1, half-width 4.303/sqrt(3) = 2.48
    expect(row).toHaveTextContent("11 [8.52, 13.48]");
    // B - A = 1 exactly: zero variance -> interval [1, 1] excludes 0
    expect(row).toHaveTextContent("1 [1, 1]");
    expect(within(row).getByText("differs")).toBeInTheDocument();
  });

  it("reports a failed run and keeps the completed replications", async () => {
    let n = 0;
    mockApi([
      ["GET", /\/health/, HEALTH],
      ["GET", /\/datasets\?/, page([dataset(1)])],
      ["POST", /\/simulations$/, (req: MockRequest) => (++n === 3 ? apiError(422, "business_rule_violation", "simulation verification failed") : fakeRun(req))],
    ]);
    renderApp("/simulation");
    await userEvent.click(await screen.findByRole("button", { name: "Run replications" }));
    expect(await screen.findByText("simulation verification failed")).toBeInTheDocument();
    expect(screen.getByRole("table", { name: "Replication results" })).toBeInTheDocument();
  });
});
