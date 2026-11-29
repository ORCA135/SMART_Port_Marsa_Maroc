import { expect, test, type Page } from "@playwright/test";

/**
 * One complete session on an empty database, through the real UI and the real API:
 * generate -> inspect/edit -> optimise -> simulate the plan against FIFO -> analyse ->
 * replay in the twin -> train and predict -> overview.
 */

async function goto(page: Page, path: string, heading: string) {
  await page.goto(path);
  await expect(page.getByRole("heading", { level: 1, name: heading })).toBeVisible();
  await expect(page.getByText("Synthetic data", { exact: false }).first()).toBeVisible();
}

test("complete workflow on a fresh database", async ({ page }) => {
  const consoleErrors: string[] = [];
  const serverErrors: string[] = [];
  page.on("console", (m) => m.type() === "error" && consoleErrors.push(m.text()));
  page.on("response", (r) => r.status() >= 500 && serverErrors.push(`${r.status()} ${r.url()}`));

  await test.step("empty platform shows empty states, not numbers", async () => {
    await goto(page, "/", "Executive Overview");
    await expect(page.getByText("API online")).toBeVisible();
    await expect(page.getByText("No completed simulation yet")).toBeVisible();
  });

  await test.step("generate a synthetic dataset", async () => {
    await goto(page, "/configuration", "Data & Configuration");
    await page.getByLabel("Name", { exact: true }).fill("e2e-normal-7");
    await page.getByLabel("Seed", { exact: true }).fill("7");
    await page.getByRole("button", { name: "Preview validation" }).click();
    await expect(page.getByText("Preview (nothing stored)")).toBeVisible();
    await page.getByRole("button", { name: "Generate and store" }).click();
    await expect(page.getByText(/Stored as dataset #1/)).toBeVisible();
    await expect(page.getByRole("heading", { name: "Dataset #1: e2e-normal-7" })).toBeVisible();
  });

  await test.step("browse operations; the database protects referenced records", async () => {
    await goto(page, "/operations", "Port Operations");
    await expect(page.getByText("30 vessels")).toBeVisible();
    await page.getByRole("button", { name: "Delete" }).first().click();
    await page.getByRole("dialog").getByRole("button", { name: "Delete" }).click();
    await expect(page.getByRole("dialog").getByRole("alert")).toContainText("Deletion refused");
    await page.getByRole("button", { name: "Cancel" }).click();
    await page.getByRole("tab", { name: "Berths" }).click();
    await expect(page.getByText(/^\d+ berths/)).toBeVisible();
  });

  await test.step("optimise berths and cranes with CP-SAT", async () => {
    await goto(page, "/optimization", "Optimization Center");
    await page.getByLabel("Time limit (s)").fill("5");
    await page.getByRole("button", { name: "Run planning" }).click();
    await expect(page.getByText("Run #1: INTEGRATED")).toBeVisible({ timeout: 90_000 });
    await expect(page.getByRole("img", { name: /Berth allocation: 30 bars/ })).toBeVisible();
    await expect(page.getByRole("img", { name: /Quay crane assignment/ })).toBeVisible();
    await page.getByRole("link", { name: "Test this plan in the Simulation Lab" }).click();
  });

  await test.step("simulate the plan against FIFO with common seeds", async () => {
    await expect(page.getByRole("heading", { level: 1, name: "Simulation & What-if Lab" })).toBeVisible();
    await expect(page.getByLabel("Plan (optimization run)")).toHaveValue("1");
    await page.getByLabel("Replications").fill("2");
    await page.getByRole("button", { name: "Run replications" }).click();
    const results = page.getByRole("table", { name: "Replication results" });
    await expect(results).toBeVisible({ timeout: 60_000 });
    await expect(results.getByRole("row", { name: /Average waiting/ })).toBeVisible();
  });

  await test.step("analyse the stored runs", async () => {
    await goto(page, "/analytics", "Performance Analytics");
    await expect(page.getByRole("table", { name: "KPI comparison" })).toBeVisible();
    const groups = page.getByRole("table", { name: "Replication groups" });
    await expect(groups.getByText(/OPTIMIZED/)).toBeVisible();
    await expect(groups.getByText(/^FIFO/)).toBeVisible();
    await expect(page.getByText("Moves handled per bucket")).toBeVisible();
  });

  await test.step("replay a run in the digital twin", async () => {
    await page.goto("/digital-twin?run=1&t=100");
    await expect(page.getByRole("heading", { level: 1, name: "Digital Twin" })).toBeVisible();
    await expect(page.getByRole("toolbar", { name: "Playback controls" })).toBeVisible();
    await expect(page.getByRole("list", { name: "Latest simulation events" })).toBeVisible();
  });

  await test.step("train models and predict a stored run", async () => {
    await goto(page, "/predictions", "AI Congestion Prediction");
    await expect(page.getByRole("region", { name: "Model limitations" })).toBeVisible();
    await page.getByLabel("Episodes", { exact: true }).fill("12");
    await page.getByRole("button", { name: "Train models" }).click();
    await expect(page.getByText(/Training run .*: \d+ models stored/)).toBeVisible({ timeout: 150_000 });
    await expect(page.getByRole("table", { name: "Trained models" }).getByText("active").first()).toBeVisible();
    await page.getByLabel("Completed simulation run").selectOption({ index: 1 });
    await page.getByRole("button", { name: "Predict with active models" }).click();
    await expect(page.getByRole("table", { name: "Per-visit predictions" })).toBeVisible();
  });

  await test.step("the overview now shows the latest verified run", async () => {
    await goto(page, "/", "Executive Overview");
    await expect(page.getByRole("list", { name: /key performance indicators/i })).toBeVisible();
    await expect(page.getByText(/Run #\d+ · dataset 1/)).toBeVisible();
    await expect(page.getByText("Congestion alerts")).toBeVisible();
  });

  expect(serverErrors).toEqual([]); // no HTTP 5xx anywhere in the session
  // the browser itself logs every 4xx (e.g. the intended 409 above): only application errors count
  expect(consoleErrors.filter((e) => !e.includes("favicon") && !e.startsWith("Failed to load resource"))).toEqual([]);
});
