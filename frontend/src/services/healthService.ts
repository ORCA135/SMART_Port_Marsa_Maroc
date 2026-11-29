import type { HealthReport } from "../types/health";
import { apiGet } from "./apiClient";

export const healthService = {
  getReport: (signal?: AbortSignal) => apiGet<HealthReport>("/health", { signal }),
};
