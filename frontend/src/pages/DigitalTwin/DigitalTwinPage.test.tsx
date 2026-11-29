import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { terminalGeometry, vesselStatusLabel } from "../../components/maps/terminalGeometry";
import { renderApp } from "../../test/renderApp";
import type { TwinLayout, TwinSession, TwinState, VesselTwin } from "../../types/digitalTwin";

const LAYOUT: TwinLayout = {
  run_id: 7, dataset_id: 2, dataset_name: "Demo - peak", strategy: "FIFO", seed: 42, end_h: 720,
  quay_length_m: 1000,
  berths: [
    { code: "B1", name: "Berth 1", length_m: 400, position_m: 0 },
    { code: "B2", name: "Berth 2", length_m: 300, position_m: 500 },
  ],
  cranes: [{ code: "QC01", name: "QC 1", productivity: 25 }, { code: "QC02", name: "QC 2", productivity: 22 }],
  yard: { capacity: 5000, zones: [{ code: "Y1", name: "Y1", capacity: 2500 }, { code: "Y2", name: "Y2", capacity: 2500 }], note: "aggregate" },
  note: "Schematic layout, not a survey-accurate map.",
};  // prettier-ignore

function vessel(code: string, extra: Partial<VesselTwin>): VesselTwin {
  return {
    visit_code: code, vessel_code: code, name: code, vessel_class: "FEEDER", length_m: 200, priority: 2,
    eta_h: 0, phase: "EXPECTED", arrival_h: null, berth: null, cranes: [], moves_total: 400, moves_done: 0,
    blocked_by_yard: false, waiting_for_exports: false, ...extra,
  };  // prettier-ignore
}

const STATE: TwinState = {
  run_id: 7, time_h: 12.5, sim_time: "2026-01-05T12:30:00Z", end_h: 720, event_index: 40, ended: false,
  summary: {
    queue_length: 1, berths_occupied: 1, berths_closed: 1, berths_total: 2, cranes_working: 1, cranes_down: 1,
    cranes_idle: 0, yard_occupancy: 2300, yard_capacity: 5000, yard_occupancy_ratio: 0.46, vessels_arrived: 2,
    vessels_departed: 0, vessels_in_port: 2, vessels_blocked_by_yard: 0, moves_handled: 100,
  },
  queue: ["VIS-0002"],
  vessels: [
    vessel("VIS-0001", { phase: "HANDLING", berth: "B1", cranes: ["QC01"], moves_done: 100, arrival_h: 1 }),
    vessel("VIS-0002", { phase: "WAITING", arrival_h: 10, priority: 1 }),
  ],
  berths: [
    { code: "B1", name: "Berth 1", length_m: 400, depth_m: 14, position_m: 0, occupant: "VIS-0001", closed: false },
    { code: "B2", name: "Berth 2", length_m: 300, depth_m: 12, position_m: 500, occupant: null, closed: true },
  ],
  cranes: [
    { code: "QC01", name: "QC 1", productivity: 25, phase: "WORKING", vessel: "VIS-0001", down_kind: null },
    { code: "QC02", name: "QC 2", productivity: 22, phase: "DOWN", vessel: null, down_kind: "FAILURE" },
  ],
  yard: { capacity: 5000, occupancy: 2300 },
  recent_events: [{ seq: 39, time_h: 12, event_type: "YARD_TRANSFER", visit_code: "VIS-0001", berth_code: "B1", crane_code: null, quantity: 50 }],
  time_note: "Simulated time, not real time.",
};  // prettier-ignore

const SESSION: TwinSession = { id: "s1", run_id: 7, playing: false, speed: 6, end_h: 720, state: STATE };
const RUNS = { items: [{ id: 7, dataset_id: 2, status: "COMPLETED", strategy: "FIFO", random_seed: 42, replication_index: 0,
  model_version: "x", started_at: null, finished_at: null, error_message: null, created_at: "2026-11-28T10:00:00Z" }],
  total: 1, limit: 50, offset: 0 };  // prettier-ignore

const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });

function mockApi(runs: unknown = RUNS) {
  let session: TwinSession = SESSION; // stateful, like the backend session
  const fetchMock = vi.fn((url: string, init?: RequestInit) => {
    if (url.includes("/digital-twin/layout")) return Promise.resolve(json(LAYOUT));
    if (url.includes("/control")) {
      const action = JSON.parse(String(init?.body)).action;
      session = { ...session, playing: action === "play", state: { ...STATE, time_h: 13 } };
      return Promise.resolve(json(session));
    }
    if (url.includes("/digital-twin/sessions")) return Promise.resolve(json(session));
    if (url.includes("/simulations")) return Promise.resolve(json(runs));
    return Promise.resolve(json({ status: "ok", components: {}, version: "0", environment: "test",
      server_time_utc: "2026-11-28T10:00:00Z", app: "x", data_notice: "" }));  // prettier-ignore
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

describe("terminal geometry", () => {
  it("places berths and vessels proportionally to the quay", () => {
    const g = terminalGeometry(LAYOUT, STATE);
    expect(g.berths[1]!.x - g.berths[0]!.x).toBeCloseTo(500 * g.scale);
    expect(g.berths[0]!.width).toBeCloseTo(400 * g.scale);
    const hull = g.berthed[0]!;
    expect(hull.vessel.visit_code).toBe("VIS-0001");
    expect(hull.x).toBeGreaterThanOrEqual(g.berths[0]!.x);
    expect(hull.x + hull.width).toBeLessThanOrEqual(g.berths[0]!.x + g.berths[0]!.width + 1e-9);
    expect(g.anchorage.map((h) => h.vessel.visit_code)).toEqual(["VIS-0002"]);
    const qc1 = g.cranes.find((c) => c.code === "QC01");
    expect(qc1 && qc1.x).toBeGreaterThan(hull.x); // working crane over its vessel
    const qc2 = g.cranes.find((c) => c.code === "QC02");
    expect(qc2 && qc2.x).toBeGreaterThanOrEqual(g.parkX); // down crane parked aside
  });

  it("labels statuses in text, not colour only", () => {
    expect(vesselStatusLabel(STATE.vessels[0]!)).toBe("HANDLING 25%");
    expect(vesselStatusLabel({ ...STATE.vessels[0]!, blocked_by_yard: true })).toBe("BLOCKED: yard full");
    expect(vesselStatusLabel({ ...STATE.vessels[0]!, phase: "MOORED", cranes: [] })).toBe("MOORED: no crane");
  });
});

describe("digital twin page", () => {
  it("renders the replayed state of the latest run", async () => {
    mockApi();
    renderApp("/digital-twin");
    const view = await screen.findByRole("img", { name: /schematic terminal view/i });
    expect(within(view).getByText(/VIS-0001/)).toHaveTextContent("VIS-0001 · HANDLING 25%");
    expect(within(view).getByText("CLOSED")).toBeInTheDocument();
    expect(within(view).getByText(/QC02.*DOWN/)).toBeInTheDocument();
    expect(screen.getByText("2026-01-05 12:30")).toBeInTheDocument();
    expect(screen.getByText(/simulated time, not real time/i)).toBeInTheDocument();
    // text alternative
    expect(screen.getByText("down (FAILURE)")).toBeInTheDocument();
    expect(screen.getByText(/VIS-0002 \(priority 1\)/)).toBeInTheDocument();
  });

  it("sends playback controls to the session", async () => {
    const fetchMock = mockApi();
    renderApp("/digital-twin");
    await screen.findByRole("img", { name: /schematic terminal view/i });
    await userEvent.click(screen.getByRole("button", { name: /next event/i }));
    await waitFor(() => {
      const call = fetchMock.mock.calls.find(([url]) => String(url).includes("/sessions/s1/control"));
      expect(call && JSON.parse(String(call[1]?.body))).toEqual({ action: "step" });
    });
    await userEvent.click(screen.getByRole("button", { name: "Play" }));
    expect(await screen.findByRole("button", { name: "Pause" })).toBeInTheDocument();
  });

  it("opens a deep link at the requested simulated time", async () => {
    const fetchMock = mockApi();
    renderApp("/digital-twin?run=7&t=300");
    await screen.findByRole("img", { name: /schematic terminal view/i });
    await waitFor(() => {
      const call = fetchMock.mock.calls.find(([url]) => String(url).includes("/sessions/s1/control"));
      expect(call && JSON.parse(String(call[1]?.body))).toEqual({ action: "seek", time_h: 300 });
    });
  });

  it("explains how to get a run when none exists", async () => {
    mockApi({ items: [], total: 0, limit: 50, offset: 0 });
    renderApp("/digital-twin");
    expect(await screen.findByText("Nothing to replay yet")).toBeInTheDocument();
  });
});
