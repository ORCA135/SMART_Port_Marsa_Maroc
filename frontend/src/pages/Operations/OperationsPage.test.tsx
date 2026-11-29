import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { HEALTH, apiError, dataset, mockApi, page } from "../../test/mockApi";
import { renderApp } from "../../test/renderApp";

const VESSEL = { id: 5, dataset_id: 1, code: "V-001", name: "Atlas", vessel_class: "FEEDER", length_m: 180, beam_m: 28, draft_m: 9.5, capacity_teu: 1500, priority: 2 };

describe("Port Operations", () => {
  it("lists the vessels of the selected dataset from the API", async () => {
    const { calls } = mockApi([
      ["GET", /\/health/, HEALTH],
      ["GET", /\/datasets\?/, page([dataset(1)])],
      ["GET", /\/vessels\?/, page([VESSEL])],
    ]);
    renderApp("/operations");
    const table = await screen.findByRole("table", { name: "Vessels" });
    expect(within(table).getByText("Atlas")).toBeInTheDocument();
    expect(within(table).getByText("180")).toBeInTheDocument();
    expect(calls.some((c) => c.url.includes("/vessels?dataset_id=1&sort=code&limit=25&offset=0"))).toBe(true);
  });

  it("creates a record and shows the server's business-rule explanation on rejection", async () => {
    const { calls } = mockApi([
      ["GET", /\/health/, HEALTH],
      ["GET", /\/datasets\?/, page([dataset(1)])],
      ["GET", /\/berths\?/, page([])],
      ["POST", /\/berths$/, apiError(422, "business_rule_violation", "berth overlaps another berth on the quay", [{ code: "overlap", message: "B1 and B2 overlap" }])],
    ]);
    renderApp("/operations");
    await userEvent.click(await screen.findByRole("tab", { name: "Berths" }));
    await userEvent.click(await screen.findByRole("button", { name: "New berth" }));
    const dialog = screen.getByRole("dialog", { name: "New berth" });
    await userEvent.type(within(dialog).getByLabelText("Code *"), "B9");
    await userEvent.type(within(dialog).getByLabelText("Name *"), "Berth 9");
    await userEvent.type(within(dialog).getByLabelText("Length (m) *"), "300");
    await userEvent.type(within(dialog).getByLabelText("Depth (m) *"), "14");
    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    const alert = await within(dialog).findByRole("alert");
    expect(alert).toHaveTextContent("berth overlaps another berth on the quay");
    expect(alert).toHaveTextContent("B1 and B2 overlap");
    const post = calls.find((c) => c.method === "POST")!;
    expect(post.body).toEqual({ dataset_id: 1, code: "B9", name: "Berth 9", length_m: 300, depth_m: 14 });
  });

  it("sends only the changed fields when editing", async () => {
    const { calls } = mockApi([
      ["GET", /\/health/, HEALTH],
      ["GET", /\/datasets\?/, page([dataset(1)])],
      ["GET", /\/vessels\?/, page([VESSEL])],
      ["PATCH", /\/vessels\/5$/, { ...VESSEL, priority: 1 }],
    ]);
    renderApp("/operations");
    await userEvent.click(await screen.findByRole("button", { name: "Edit" }));
    const dialog = screen.getByRole("dialog");
    const priority = within(dialog).getByLabelText("Priority (1 = highest)");
    await userEvent.clear(priority);
    await userEvent.type(priority, "1");
    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(calls.find((c) => c.method === "PATCH")!.body).toEqual({ priority: 1 });
  });

  it("makes a locked dataset read-only", async () => {
    mockApi([
      ["GET", /\/health/, HEALTH],
      ["GET", /\/datasets\?/, page([dataset(1, { is_locked: true, is_baseline: true })])],
      ["GET", /\/vessels\?/, page([VESSEL])],
    ]);
    renderApp("/operations");
    expect(await screen.findByText(/locked baseline dataset/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "New vessel" })).toBeDisabled();
    await screen.findByText("Atlas");
    expect(screen.queryByRole("button", { name: "Edit" })).toBeNull();
  });
});
