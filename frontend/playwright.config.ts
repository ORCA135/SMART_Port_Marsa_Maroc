import { defineConfig } from "@playwright/test";

/**
 * End-to-end tests: real browser -> Vite (proxy) -> FastAPI -> fresh SQLite database.
 * Uses the locally installed Microsoft Edge (PW_CHANNEL=chrome or chromium to change).
 */
export default defineConfig({
  testDir: "./e2e",
  testMatch: /.*\.e2e\.ts$/,
  timeout: 180_000,
  expect: { timeout: 30_000 },
  fullyParallel: false,
  workers: 1,
  retries: 0,
  reporter: [["list"]],
  use: {
    baseURL: "http://127.0.0.1:5174",
    channel: process.env.PW_CHANNEL ?? "msedge",
    viewport: { width: 1440, height: 1000 },
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
  webServer: [
    {
      command: "node e2e/start-backend.mjs",
      url: "http://127.0.0.1:8001/api/v1/health/ready",
      timeout: 120_000,
      reuseExistingServer: false,
    },
    {
      command: "npx vite --port 5174 --strictPort",
      url: "http://127.0.0.1:5174",
      env: { VITE_API_PROXY_TARGET: "http://127.0.0.1:8001" },
      timeout: 60_000,
      reuseExistingServer: false,
    },
  ],
});
