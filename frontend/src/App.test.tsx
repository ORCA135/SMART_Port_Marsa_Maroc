import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { NAV_ITEMS } from "./config/navigation";
import { renderApp } from "./test/renderApp";
import type { HealthReport } from "./types/health";

const HEALTHY: HealthReport = {
  status: "ok",
  app: "Smart Port Digital Twin",
  version: "0.1.0",
  environment: "test",
  server_time_utc: "2026-11-28T10:00:00Z",
  data_notice: "All terminal data in this platform is SYNTHETIC.",
  components: {
    database: { status: "up", latency_ms: 1.25, detail: "postgresql" },
    task_queue: { status: "disabled", latency_ms: null, detail: "synchronous development mode" },
  },
};

const EMPTY_PAGE = { items: [], total: 0, limit: 5, offset: 0 };

const RUN = {
  id: 12,
  dataset_id: 3,
  status: "COMPLETED",
  strategy: "FIFO",
  random_seed: 42,
  replication_index: 0,
  model_version: "terminal-des/1.0.0",
  started_at: "2026-11-28T10:00:00Z",
  finished_at: "2026-11-28T10:00:01Z",
  error_message: null,
  created_at: "2026-11-28T10:00:00Z",
};

const RUN_DETAIL = {
  ...RUN,
  configuration: {},
  summary: {},
  kpis: [
    { metric: "avg_waiting_time_h", value: 0.7612, unit: "h", details: { formula: "mean(...)" } },
    { metric: "berth_occupancy_rate_pct", value: 21.46, unit: "%", details: {} },
    { metric: "throughput_moves", value: 19426, unit: "moves", details: {} },
    { metric: "avg_turnaround_time_h", value: null, unit: "h", details: { reason: "no completed vessel" } },
    { metric: "observation_window_h", value: 723.4, unit: "h", details: {} },
  ],
};

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

/** URL-routed fetch mock: health report + simulation endpoints. */
function mockFetchJson(health: unknown, runs: { list?: unknown; detail?: unknown } = {}) {
  const fetchMock = vi.fn((url: string) => {
    if (url.includes("/timeseries")) {
      return Promise.resolve(json({ run_id: 12, bucket_h: 24, yard_capacity: 1000, note: "", rows: [] }));
    }
    if (url.includes("/datasets")) return Promise.resolve(json(EMPTY_PAGE));
    if (url.includes("/simulations/")) return Promise.resolve(json(runs.detail ?? RUN_DETAIL));
    if (url.includes("/simulations")) return Promise.resolve(json(runs.list ?? EMPTY_PAGE));
    return Promise.resolve(json(health));
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

describe("application shell", () => {
  it("renders every navigation entry", async () => {
    mockFetchJson(HEALTHY);
    renderApp("/");
    const nav = await screen.findByRole("navigation", { name: /main navigation/i });
    for (const item of NAV_ITEMS) {
      expect(within(nav).getByRole("link", { name: item.label })).toBeInTheDocument();
    }
  });

  it("always shows the synthetic-data label", async () => {
    mockFetchJson(HEALTHY);
    renderApp("/");
    expect(await screen.findByText("Synthetic data")).toBeInTheDocument(); // header badge
  });

  it("navigates between pages", async () => {
    mockFetchJson(HEALTHY);
    renderApp("/");
    await userEvent.click(await screen.findByRole("link", { name: "Optimization Center" }));
    expect(
      await screen.findByRole("heading", { level: 1, name: "Optimization Center" }),
    ).toBeInTheDocument();
  });

  it("no longer shows placeholder modules on any page", async () => {
    mockFetchJson(HEALTHY);
    for (const item of NAV_ITEMS) {
      const { unmount } = renderApp(item.path);
      expect(await screen.findByRole("heading", { level: 1 })).toBeInTheDocument();
      expect(screen.queryByText(/scheduled for milestone/i)).toBeNull();
      unmount();
    }
  });

  it("always shows the synthetic-data limitation of the prediction models", async () => {
    mockFetchJson(HEALTHY);
    renderApp("/predictions");
    const panel = await screen.findByRole("region", { name: /model limitations/i });
    expect(panel).toHaveTextContent(/trained exclusively on synthetic data/i);
    expect(panel).toHaveTextContent(/not been validated against real data/i);
  });

  it("shows a not-found page for unknown routes", async () => {
    mockFetchJson(HEALTHY);
    renderApp("/nope");
    expect(await screen.findByText("Page not found")).toBeInTheDocument();
  });
});

describe("executive overview", () => {
  it("displays the real health report returned by the API", async () => {
    const fetchMock = mockFetchJson(HEALTHY);
    renderApp("/");
    expect(await screen.findByText("1.3 ms")).toBeInTheDocument();
    expect(screen.getByText("postgresql")).toBeInTheDocument();
    expect(screen.getByText("API online")).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledWith("/api/v1/health", expect.anything());
  });

  it("shows empty states instead of KPI values when no run exists", async () => {
    mockFetchJson(HEALTHY);
    renderApp("/");
    expect(await screen.findByText("No completed simulation yet")).toBeInTheDocument();
    expect(await screen.findByText("No simulation runs yet")).toBeInTheDocument();
    expect(screen.queryByRole("list", { name: /key performance indicators/i })).toBeNull();
  });

  it("shows the KPIs of the latest completed run with its provenance", async () => {
    mockFetchJson(HEALTHY, { list: { items: [RUN], total: 1, limit: 5, offset: 0 } });
    renderApp("/");
    const tiles = await screen.findByRole("list", { name: /key performance indicators/i });
    expect(within(tiles).getByText("0.8")).toBeInTheDocument(); // 0.7612 h
    expect(within(tiles).getByText("21.5")).toBeInTheDocument(); // 21.46 %
    expect(within(tiles).getByText("19.4K")).toBeInTheDocument(); // compact
    // undefined KPI: dash + the engine's reason, never a fabricated 0
    expect(within(tiles).getByText("no completed vessel")).toBeInTheDocument();
    expect(screen.getByText(/run #12 · dataset 3 · FIFO · seed 42/i)).toBeInTheDocument();
    expect(screen.getByRole("table", { name: /most recent simulation runs/i })).toBeInTheDocument();
  });

  it("reports an offline backend with an accessible alert", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("Failed to fetch")));
    renderApp("/");
    const alerts = await screen.findAllByRole("alert");
    expect(alerts.some((a) => /backend not reachable/i.test(a.textContent ?? ""))).toBe(true);
    expect(screen.getByText("API offline")).toBeInTheDocument();
  });
});
