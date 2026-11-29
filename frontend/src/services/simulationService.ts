import type { Page, SimulationRun, SimulationRunDetail } from "../types/simulation";
import { apiGet } from "./apiClient";

export const simulationService = {
  listRuns: (params: { limit?: number; status?: string } = {}, signal?: AbortSignal) => {
    const query = new URLSearchParams({ limit: String(params.limit ?? 5), sort: "-id" });
    if (params.status) query.set("status", params.status);
    return apiGet<Page<SimulationRun>>(`/simulations?${query.toString()}`, { signal });
  },
  getRun: (id: number, signal?: AbortSignal) =>
    apiGet<SimulationRunDetail>(`/simulations/${id}`, { signal }),
};
