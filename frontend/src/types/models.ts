/** Backend resource types (mirrors app/schemas). */
import type { KPI } from "./simulation";

export interface Dataset {
  id: number;
  name: string;
  description: string | null;
  kind: "SYNTHETIC" | "MANUAL" | "IMPORTED";
  profile: string | null;
  random_seed: number | null;
  generator_version: string | null;
  start_time: string;
  horizon_hours: number;
  is_baseline: boolean;
  is_locked: boolean;
  modified_after_generation: boolean;
  validation_status: "NOT_VALIDATED" | "VALID" | "VALID_WITH_WARNINGS" | "INVALID";
  validated_at: string | null;
  created_at: string;
}

export interface ValidationIssue {
  code: string;
  message: string;
  entity: string | null;
}

export interface ValidationReport {
  status: string;
  error_count: number;
  warning_count: number;
  errors: ValidationIssue[];
  warnings: ValidationIssue[];
  stats: Record<string, unknown>;
}

export interface DatasetDetail extends Dataset {
  config: Record<string, unknown>;
  validation_report: ValidationReport | null;
  counts: Record<string, number>;
}

export interface PlanRow {
  visit_code: string;
  berth_code: string;
  berth_start_h: number;
  handling_start_h: number;
  handling_end_h: number;
  departure_h: number;
  n_cranes: number;
  cranes: string[];
}

export interface SolverPhase {
  mode: string;
  status: string;
  has_solution: boolean;
  solver_objective_h: number | null;
  best_bound_h: number | null;
  gap: number | null;
  wall_time_s: number;
}

export interface OptimizationResult {
  method: string;
  status: string;
  has_solution: boolean;
  horizon_h: number;
  plan: PlanRow[];
  crane_identities: boolean;
  evaluation: {
    terms_h: Record<string, number>;
    weighted: Record<string, number>;
    objective: number;
    metrics: Record<string, number>;
  } | null;
  feasibility: { passed: boolean; issue_count: number; issues: ValidationIssue[] };
  phases: SolverPhase[];
  diagnostics: ValidationIssue[];
  baseline_fifo: { objective?: number; metrics?: Record<string, number> };
  comparison: { fifo_objective: number; objective: number; improvement_pct: number; comparable: boolean; note: string } | null;
  notes: string[];
  runtime_s: number;
}

export interface OptimizationRun {
  id: number;
  dataset_id: number;
  method: string;
  status: string;
  solver: string;
  solver_status: string | null;
  objective_value: number | null;
  runtime_s: number | null;
  algorithm_version: string;
  error_message: string | null;
  created_at: string;
}

export interface OptimizationRunDetail extends OptimizationRun {
  objective_weights: Record<string, number>;
  parameters: Record<string, unknown>;
  result: OptimizationResult | null;
  kpis: KPI[];
}

export interface MLModel {
  id: number;
  version: string;
  task: "WAITING_TIME_H" | "CONGESTION_RISK";
  algorithm: string;
  kind: "baseline" | "learner";
  training_run: string;
  is_active: boolean;
  selected_on_validation: boolean;
  hyperparameters: Record<string, unknown>;
  metrics: {
    validation: Record<string, unknown>;
    test: Record<string, unknown> & {
      bootstrap_ci?: { low: number; high: number; metric: string };
      confusion_matrix?: { labels: string[]; rows_true_cols_predicted: number[][] };
      per_class?: Record<string, { precision: number; recall: number; f1: number; support: number }>;
    };
    importances: { feature: string; importance_mean: number; importance_std: number }[];
  };
  training_spec: Record<string, unknown>;
  created_at: string;
}

export interface RunPrediction {
  visit_code: string;
  predicted_waiting_h: number;
  predicted_risk: string;
  risk_probabilities: Record<string, number>;
  simulated_waiting_h: number | null;
  simulated_risk: string | null;
}

export interface RunPredictions {
  simulation_run_id: number;
  dataset_id: number;
  waiting_model: { id: number; version: string; algorithm: string };
  risk_model: { id: number; version: string; algorithm: string };
  agreement_with_simulation: Record<string, unknown>;
  items: RunPrediction[];
  limitations: string;
}

export interface TimeseriesRow {
  bucket: number;
  start_h: number;
  end_h: number;
  hours: number;
  moves: number;
  arrivals: number;
  departures: number;
  avg_queue: number | null;
  max_queue: number;
  avg_berths_occupied: number | null;
  avg_cranes_down: number | null;
  yard_occupancy_end: number;
}

export interface Timeseries {
  run_id: number;
  bucket_h: number;
  yard_capacity: number;
  rows: TimeseriesRow[];
  note: string;
}
