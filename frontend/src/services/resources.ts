import type { DatasetDetail, Dataset, MLModel, OptimizationRun, OptimizationRunDetail, RunPredictions, Timeseries } from "../types/models";
import type { Page, SimulationRunDetail } from "../types/simulation";
import { API_BASE, ApiError, apiGet, apiSend, operatorHeaders } from "./apiClient";

export type Query = Record<string, string | number | boolean | null | undefined>;

export function qs(params: Query): string {
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== null && v !== "") q.set(k, String(v));
  const s = q.toString();
  return s ? `?${s}` : "";
}

/** Generic dataset-scoped CRUD resource. */
export const resource = {
  list: <T>(path: string, params: Query, signal?: AbortSignal) => apiGet<Page<T>>(`${path}${qs(params)}`, { signal }),
  create: <T>(path: string, body: unknown) => apiSend<T>("POST", path, body),
  update: <T>(path: string, id: number, body: unknown) => apiSend<T>("PATCH", `${path}/${id}`, body),
  remove: (path: string, id: number) => apiSend<null>("DELETE", `${path}/${id}`),
};

export const datasetService = {
  list: (signal?: AbortSignal) => apiGet<Page<Dataset>>("/datasets?limit=200&sort=-id", { signal }),
  get: (id: number, signal?: AbortSignal) => apiGet<DatasetDetail>(`/datasets/${id}`, { signal }),
  update: (id: number, body: Partial<Pick<Dataset, "name" | "description" | "is_locked" | "is_baseline">>) =>
    apiSend<DatasetDetail>("PATCH", `/datasets/${id}`, body),
  remove: (id: number) => apiSend<null>("DELETE", `/datasets/${id}`),
  validate: (id: number) => apiSend<DatasetDetail>("POST", `/datasets/${id}/validate`),
  createManual: (name: string) => apiSend<DatasetDetail>("POST", "/datasets", { name }),
  exportUrl: (id: number, entity: string) => `${API_BASE}/datasets/${id}/export/${entity}.csv`,
  importCsv: async (id: number, entity: string, csv: string) => {
    const response = await fetch(`${API_BASE}/datasets/${id}/import/${entity}`, {
      method: "POST",
      headers: { "Content-Type": "text/csv", Accept: "application/json", ...operatorHeaders() },
      body: csv,
    });
    const body = await response.json().catch(() => null);
    if (!response.ok) {
      const err = body?.error;
      throw new ApiError(response.status, err?.code ?? "http_error", err?.message ?? `HTTP ${response.status}`,
        err?.request_id, err?.details ?? []);
    }
    return body as { inserted: number; ignored_columns: string[] };
  },
};

export const generationService = {
  profiles: (signal?: AbortSignal) => apiGet<Record<string, Record<string, unknown>>>("/data-generation/profiles", { signal }),
  preview: (body: unknown) => apiSend<{ validation: Record<string, unknown> }>("POST", "/data-generation/preview", body),
  generate: (body: unknown) => apiSend<{ dataset: Dataset; validation: Record<string, unknown> }>("POST", "/data-generation", body),
};

export const simulationApi = {
  run: (body: unknown) => apiSend<SimulationRunDetail>("POST", "/simulations", body),
  get: (id: number, signal?: AbortSignal) => apiGet<SimulationRunDetail>(`/simulations/${id}`, { signal }),
  list: (params: Query, signal?: AbortSignal) =>
    apiGet<Page<import("../types/simulation").SimulationRun>>(`/simulations${qs(params)}`, { signal }),
  timeseries: (id: number, bucketH = 24, signal?: AbortSignal) =>
    apiGet<Timeseries>(`/simulations/${id}/timeseries?bucket_h=${bucketH}`, { signal }),
};

export const optimizationApi = {
  run: (body: unknown) => apiSend<OptimizationRunDetail>("POST", "/optimizations", body),
  get: (id: number, signal?: AbortSignal) => apiGet<OptimizationRunDetail>(`/optimizations/${id}`, { signal }),
  list: (params: Query, signal?: AbortSignal) => apiGet<Page<OptimizationRun>>(`/optimizations${qs(params)}`, { signal }),
};

export const predictionApi = {
  models: (params: Query, signal?: AbortSignal) => apiGet<Page<MLModel>>(`/predictions/models${qs(params)}`, { signal }),
  train: (body: unknown) => apiSend<{ training_run: string; models: MLModel[] }>("POST", "/predictions/models/train", body),
  activate: (id: number) => apiSend<MLModel>("POST", `/predictions/models/${id}/activate`),
  forRun: (runId: number) => apiSend<RunPredictions>("POST", `/predictions/simulation-runs/${runId}`),
};
