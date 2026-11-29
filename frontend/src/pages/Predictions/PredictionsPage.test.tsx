import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { HEALTH, mockApi, page } from "../../test/mockApi";
import { renderApp } from "../../test/renderApp";

const model = (id: number, extra: Record<string, unknown>) => ({
  id, version: `m-${id}`, task: "WAITING_TIME_H", algorithm: "random_forest", kind: "learner", training_run: "tr-1",
  is_active: false, selected_on_validation: false, hyperparameters: {}, training_spec: {}, created_at: "2026-11-28T10:00:00Z",
  metrics: { validation: { mae_h: 0.6 }, test: { mae_h: 0.675, rmse_h: 1.2, r2: 0.75, n: 400, bootstrap_ci: { low: 0.493, high: 0.886, metric: "mae_h" } }, importances: [] },
  ...extra,
});  // prettier-ignore

const RF = model(1, { is_active: true, selected_on_validation: true, metrics: { ...model(1, {}).metrics, importances: [{ feature: "queue_moves", importance_mean: 0.41, importance_std: 0.02 }] } });
const XGB = model(2, {
  task: "CONGESTION_RISK", algorithm: "xgboost",
  metrics: {
    validation: { macro_f1: 0.8 }, importances: [],
    test: { macro_f1: 0.809, accuracy: 0.85, n: 400, confusion_matrix: { labels: ["LOW", "MEDIUM", "HIGH"], rows_true_cols_predicted: [[200, 10, 0], [12, 90, 8], [1, 9, 70]] } },
  },
});  // prettier-ignore

describe("AI Congestion Prediction", () => {
  it("shows the model registry with test metrics, CIs and importances", async () => {
    mockApi([["GET", /\/health/, HEALTH], ["GET", /\/predictions\/models/, page([RF, XGB])], ["GET", /\/simulations\?/, page([])]]);
    renderApp("/predictions");
    const table = await screen.findByRole("table", { name: "Trained models" });
    expect(within(table).getByText("[0.493, 0.886]")).toBeInTheDocument();
    expect(within(table).getByText("active")).toBeInTheDocument();
    expect(screen.getByText("Model #1: random_forest")).toBeInTheDocument(); // active model detail by default
    expect(screen.getByText("queue_moves")).toBeInTheDocument();
    await userEvent.click(within(table).getAllByRole("button", { name: "Details" })[1]!);
    const cm = await screen.findByRole("table", { name: /confusion matrix/i });
    expect(within(cm).getByText("90")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Activate" })).toBeInTheDocument();
  });

  it("predicts a stored run and compares with its simulated outcomes", async () => {
    const run = { id: 12, dataset_id: 3, status: "COMPLETED", strategy: "FIFO", random_seed: 42 };
    const { calls } = mockApi([
      ["GET", /\/health/, HEALTH],
      ["GET", /\/predictions\/models/, page([RF])],
      ["GET", /\/simulations\?/, page([run])],
      ["POST", /\/predictions\/simulation-runs\/12$/, {
        simulation_run_id: 12, dataset_id: 3, waiting_model: { id: 1, version: "m-1", algorithm: "random_forest" },
        risk_model: { id: 2, version: "m-2", algorithm: "xgboost" }, limitations: "synthetic",
        agreement_with_simulation: { note: "single synthetic run", visits_compared: 1, mae_h: 0.5, rmse_h: 0.5, risk_accuracy: 1, risk_macro_f1: 1 },
        items: [{ visit_code: "VIS-0001", predicted_waiting_h: 2.5, predicted_risk: "MEDIUM", risk_probabilities: {}, simulated_waiting_h: 3, simulated_risk: "MEDIUM" }],
      }],
    ]);  // prettier-ignore
    renderApp("/predictions");
    await screen.findByRole("option", { name: /#12 · dataset 3/ });
    await userEvent.selectOptions(screen.getByLabelText("Completed simulation run"), "12");
    await userEvent.click(screen.getByRole("button", { name: "Predict with active models" }));
    const rows = await screen.findByRole("table", { name: "Per-visit predictions" });
    expect(within(rows).getByText("VIS-0001")).toBeInTheDocument();
    expect(within(rows).getByText("2.5")).toBeInTheDocument();
    expect(screen.getByText("single synthetic run")).toBeInTheDocument();
    expect(calls.some((c) => c.method === "POST" && c.url.endsWith("/predictions/simulation-runs/12"))).toBe(true);
  });

  it("trains with the requested episodes", async () => {
    const { calls } = mockApi([
      ["GET", /\/health/, HEALTH],
      ["GET", /\/predictions\/models/, page([])],
      ["GET", /\/simulations\?/, page([])],
      ["POST", /\/predictions\/models\/train$/, { training_run: "tr-9", report: {}, models: [RF] }],
    ]);
    renderApp("/predictions");
    expect(await screen.findByText(/No model trained yet/)).toBeInTheDocument();
    const ep = screen.getByLabelText("Episodes");
    await userEvent.clear(ep);
    await userEvent.type(ep, "16");
    await userEvent.click(screen.getByRole("button", { name: "Train models" }));
    expect(await screen.findByText(/Training run tr-9: 1 models stored/)).toBeInTheDocument();
    expect(calls.find((c) => c.method === "POST")!.body).toEqual({ episodes: 16, base_seed: 1000 });
  });
});
