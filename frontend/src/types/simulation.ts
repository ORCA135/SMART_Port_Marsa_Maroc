/** Mirrors backend `app/schemas/simulation.py`. */
export type RunStatus = "PENDING" | "RUNNING" | "COMPLETED" | "FAILED" | "CANCELLED";

export interface KPI {
  metric: string;
  value: number | null;
  unit: string;
  details: Record<string, unknown> | null;
}

export interface SimulationRun {
  id: number;
  dataset_id: number;
  status: RunStatus;
  strategy: string;
  random_seed: number;
  replication_index: number;
  model_version: string;
  started_at: string | null;
  finished_at: string | null;
  error_message: string | null;
  created_at: string;
}

export interface SimulationRunDetail extends SimulationRun {
  configuration: Record<string, unknown>;
  summary: Record<string, unknown> | null;
  kpis: KPI[];
}

export interface Page<T> {
  items: T[];
  total: number;
  limit: number;
  offset: number;
}
