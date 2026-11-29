import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { HEALTH, dataset, mockApi, page } from "../../test/mockApi";
import { renderApp } from "../../test/renderApp";

const base = { dataset_id: 1, solver: "OR-Tools CP-SAT 9.15", algorithm_version: "opt/1", error_message: null, created_at: "2026-11-28T10:00:00Z", objective_weights: {}, parameters: {}, kpis: [] };
const RESULT = {
  method: "INTEGRATED", status: "OPTIMAL", has_solution: true, horizon_h: 48, crane_identities: true,
  plan: [{ visit_code: "VIS-0001", berth_code: "B1", berth_start_h: 0, handling_start_h: 1, handling_end_h: 8, departure_h: 8.5, n_cranes: 2, cranes: ["QC01", "QC02"] }],
  evaluation: { terms_h: { weighted_waiting: 0, turnaround: 8.5, crane_hours: 14, lateness: 0 }, weighted: {}, objective: 2.4, metrics: { avg_waiting_h: 0 } },
  feasibility: { passed: true, issue_count: 0, issues: [] },
  phases: [{ mode: "INTEGRATED", status: "OPTIMAL", has_solution: true, solver_objective_h: 2.4, best_bound_h: 2.4, gap: 0, wall_time_s: 0.31 }],
  diagnostics: [], baseline_fifo: { objective: 3 },
  comparison: { fifo_objective: 3, objective: 2.4, improvement_pct: 20, comparable: true, note: "" },
  notes: ["Proven optimal for the model."], runtime_s: 0.4,
};  // prettier-ignore
const INFEASIBLE = {
  ...RESULT, status: "INFEASIBLE", has_solution: false, plan: [], evaluation: null, comparison: null, notes: [],
  phases: [{ ...RESULT.phases[0], status: "INFEASIBLE", has_solution: false, gap: null }],
  diagnostics: [{ code: "no_compatible_berth", message: "VIS-0003 (draft 16 m) fits no berth", entity: "VIS-0003" }],
};  // prettier-ignore
const RUN9 = { ...base, id: 9, method: "INTEGRATED", status: "COMPLETED", solver_status: "OPTIMAL", objective_value: 2.4, runtime_s: 0.4, result: RESULT };
const RUN4 = { ...base, id: 4, method: "BAP", status: "COMPLETED", solver_status: "INFEASIBLE", objective_value: null, runtime_s: 0.1, result: INFEASIBLE };

describe("Optimization Center", () => {
  it("runs a plan with the chosen parameters and shows solver status, objective and Gantt", async () => {
    const { calls } = mockApi([
      ["GET", /\/health/, HEALTH],
      ["GET", /\/datasets\?/, page([dataset(1)])],
      ["GET", /\/optimizations\?/, page([])],
      ["POST", /\/optimizations$/, RUN9],
      ["GET", /\/optimizations\/9$/, RUN9],
    ]);
    renderApp("/optimization");
    const limit = await screen.findByLabelText("Time limit (s)");
    await userEvent.clear(limit);
    await userEvent.type(limit, "5");
    await userEvent.click(screen.getByRole("button", { name: "Run planning" }));
    expect(await screen.findByText("Run #9: INTEGRATED")).toBeInTheDocument();
    expect(screen.getByText(/−20% vs FIFO/)).toBeInTheDocument();
    expect(screen.getByRole("img", { name: /VIS-0001 at B1/ })).toBeInTheDocument();
    expect(screen.getByRole("img", { name: /QC02 works on VIS-0001/ })).toBeInTheDocument();
    const body = calls.find((c) => c.method === "POST")!.body as { parameters: Record<string, unknown> };
    expect(body).toMatchObject({
      dataset_id: 1, method: "INTEGRATED",
      parameters: { time_limit_s: 5, slot_minutes: 15, weights: { alpha: 1, beta: 0.2, gamma: 0.05, delta: 2 } },
    });  // prettier-ignore
    expect(body.parameters).not.toHaveProperty("planning_horizon_h");
  });

  it("shows infeasibility diagnostics instead of a plan", async () => {
    mockApi([
      ["GET", /\/health/, HEALTH],
      ["GET", /\/datasets\?/, page([dataset(1)])],
      ["GET", /\/optimizations\?/, page([RUN4])],
      ["GET", /\/optimizations\/4$/, RUN4],
    ]);
    renderApp("/optimization");
    await userEvent.click(await screen.findByRole("button", { name: "View" }));
    const why = await screen.findByText("Why it is infeasible");
    expect(within(why.parentElement!).getByText(/fits no berth/)).toBeInTheDocument();
    expect(screen.getByText(/no solution under these settings/i)).toBeInTheDocument();
    expect(screen.queryByRole("img", { name: /Berth allocation/ })).toBeNull();
  });
});
