import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { HEALTH, apiError, dataset, mockApi, page } from "../../test/mockApi";
import { renderApp } from "../../test/renderApp";

const DETAIL = {
  ...dataset(1), config: { seed: 42 }, counts: { vessels: 30, berths: 4 },
  validation_report: { status: "VALID_WITH_WARNINGS", error_count: 0, warning_count: 1, errors: [], stats: {},
    warnings: [{ code: "yard_peak", message: "yard peak 96% of capacity", entity: null }] },
};  // prettier-ignore

const routes = (extra: [string, RegExp, unknown][] = []) => [
  ["GET", /\/health/, HEALTH],
  ["GET", /\/datasets\?/, page([dataset(1)])],
  ["GET", /\/datasets\/1$/, DETAIL],
  ["GET", /\/data-generation\/profiles/, { normal: { profile: "normal", seed: 42 }, peak: {}, disruption: {} }],
  ...extra,
] as [string, RegExp, unknown][];

describe("Data & Configuration", () => {
  it("shows the selected dataset with counts, validation report and CSV links", async () => {
    mockApi(routes());
    renderApp("/configuration");
    expect(await screen.findByText("Dataset #1: ds-1")).toBeInTheDocument();
    expect(screen.getByText("yard peak 96% of capacity")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "vessels.csv" })).toHaveAttribute("href", "/api/v1/datasets/1/export/vessels.csv");
  });

  it("previews then generates a dataset with profile and seed", async () => {
    const { calls } = mockApi(routes([
      ["POST", /\/data-generation\/preview$/, { profile: "peak", seed: 7, generator_version: "g", validation: { status: "VALID", error_count: 0, warning_count: 0, errors: [], warnings: [] } }],
      ["POST", /\/data-generation$/, { dataset: dataset(2, { name: "peak-7", profile: "peak" }), validation: {} }],
    ]));  // prettier-ignore
    renderApp("/configuration");
    await userEvent.selectOptions(await screen.findByLabelText("Profile"), "peak");
    const seed = screen.getByLabelText("Seed");
    await userEvent.clear(seed);
    await userEvent.type(seed, "7");
    await userEvent.click(screen.getByRole("button", { name: "Preview validation" }));
    expect(await screen.findByText(/Preview \(nothing stored\)/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Generate and store" }));
    expect(await screen.findByText(/Stored as dataset #2/)).toBeInTheDocument();
    const posts = calls.filter((c) => c.method === "POST");
    expect(posts[0]!.body).toEqual({ name: "synthetic-peak-7", profile: "peak", seed: 7 });
    expect(posts[1]!.url).toMatch(/\/data-generation$/);
  });

  it("shows why the server refused an edited configuration", async () => {
    const { calls } = mockApi(routes([
      ["POST", /\/data-generation$/, apiError(422, "validation_error", "Request validation failed", [{ loc: ["body", "config", "demand", "n_visits"], msg: "Input should be greater than or equal to 1" }])],
    ]));  // prettier-ignore
    renderApp("/configuration");
    await userEvent.click(await screen.findByRole("button", { name: /Edit the assumptions/ }));
    const editor = screen.getByLabelText(/Configuration \(JSON/);
    expect(editor).toHaveValue(JSON.stringify({ profile: "normal", seed: 42 }, null, 2));
    await userEvent.click(screen.getByRole("button", { name: "Generate and store" }));
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("config.demand.n_visits");
    expect(alert).toHaveTextContent("greater than or equal to 1");
    expect((calls.find((c) => c.method === "POST")!.body as { config: unknown }).config).toEqual({ profile: "normal", seed: 42 });
  });

  it("deletes a dataset only after confirmation", async () => {
    const { calls } = mockApi(routes([["DELETE", /\/datasets\/1$/, null]]));
    renderApp("/configuration");
    await userEvent.click(await screen.findByRole("button", { name: "Delete" }));
    const dialog = screen.getByRole("dialog", { name: /Delete dataset #1/ });
    expect(calls.some((c) => c.method === "DELETE")).toBe(false);
    await userEvent.click(within(dialog).getByRole("button", { name: "Delete permanently" }));
    await waitFor(() => expect(calls.some((c) => c.method === "DELETE")).toBe(true));
  });

  it("disables destructive actions on the locked baseline", async () => {
    mockApi([
      ["GET", /\/health/, HEALTH],
      ["GET", /\/datasets\?/, page([dataset(1, { is_baseline: true, is_locked: true })])],
      ["GET", /\/datasets\/1$/, { ...DETAIL, is_baseline: true, is_locked: true }],
      ["GET", /\/data-generation\/profiles/, {}],
    ]);
    renderApp("/configuration");
    expect(await screen.findByRole("button", { name: "Delete" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Unlock" })).toBeDisabled();
    expect(screen.queryByText(/CSV import/)).toBeNull();
  });
});
