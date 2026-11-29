/** Mirrors backend `app/schemas/health.py`. */
export type ComponentStatus = "up" | "down" | "disabled";

export interface ComponentHealth {
  status: ComponentStatus;
  latency_ms: number | null;
  detail: string | null;
}

export interface HealthReport {
  status: "ok" | "degraded" | "down";
  app: string;
  version: string;
  environment: string;
  /** Real wall-clock time on the server — never simulated time. */
  server_time_utc: string;
  data_notice: string;
  components: Record<string, ComponentHealth>;
}
