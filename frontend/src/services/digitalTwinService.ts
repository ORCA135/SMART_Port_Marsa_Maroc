import type { ControlAction, TwinLayout, TwinSession } from "../types/digitalTwin";
import { apiGet, apiSend } from "./apiClient";

export const digitalTwinService = {
  layout: (runId: number, signal?: AbortSignal) =>
    apiGet<TwinLayout>(`/digital-twin/layout?run_id=${runId}`, { signal }),
  createSession: (runId: number, speed = 6) =>
    apiSend<TwinSession>("POST", "/digital-twin/sessions", { run_id: runId, speed }),
  getSession: (id: string, signal?: AbortSignal) =>
    apiGet<TwinSession>(`/digital-twin/sessions/${id}`, { signal }),
  control: (id: string, action: ControlAction, extra: { time_h?: number; speed?: number } = {}) =>
    apiSend<TwinSession>("POST", `/digital-twin/sessions/${id}/control`, { action, ...extra }),
};
