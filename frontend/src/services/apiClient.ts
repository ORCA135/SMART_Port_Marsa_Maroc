import { clearOperatorToken, getOperatorToken } from "../store/accessStore";
import type { ApiErrorBody } from "../types/api";

/** Base path of the versioned REST API. Same-origin in dev thanks to the Vite proxy. */
export const API_BASE = import.meta.env.VITE_API_BASE_URL ?? "/api/v1";

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly requestId?: string;
  details: Array<Record<string, unknown>>;

  constructor(
    status: number,
    code: string,
    message: string,
    requestId?: string,
    details: Array<Record<string, unknown>> = [],
  ) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.requestId = requestId;
    this.details = details;
  }
}

function isErrorBody(value: unknown): value is ApiErrorBody {
  return (
    typeof value === "object" &&
    value !== null &&
    "error" in value &&
    typeof (value as ApiErrorBody).error?.message === "string"
  );
}

/**
 * Typed JSON fetch against the backend.
 * `acceptStatuses` lets callers treat non-2xx codes (e.g. 503 readiness) as data.
 */
export async function apiGet<T>(
  path: string,
  options: { signal?: AbortSignal; acceptStatuses?: number[]; headers?: Record<string, string> } = {},
): Promise<T> {
  return request<T>(
    path,
    { headers: { Accept: "application/json", ...options.headers }, signal: options.signal },
    options.acceptStatuses,
  );
}

/** JSON request with a body (POST / PATCH / DELETE). Carries the operator token, if any. */
export async function apiSend<T>(
  method: "POST" | "PATCH" | "DELETE",
  path: string,
  body?: unknown,
): Promise<T> {
  return request<T>(path, {
    method,
    headers: { Accept: "application/json", "Content-Type": "application/json", ...operatorHeaders() },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
}

/**
 * The token may only travel over HTTPS, or to the developer's own machine. Over plain HTTP to
 * another host it is withheld (the server then answers 401 and nothing leaks).
 */
export function canSendToken(apiBase: string = API_BASE): boolean {
  const url = new URL(apiBase, window.location.href);
  return url.protocol === "https:" || ["localhost", "127.0.0.1", "[::1]"].includes(url.hostname);
}

/** `Authorization: Bearer …` when an operator is signed in (memory only, never logged). */
export function operatorHeaders(token: string | null = getOperatorToken()): Record<string, string> {
  return token && canSendToken() ? { Authorization: `Bearer ${token}` } : {};
}

async function request<T>(path: string, init: RequestInit, acceptStatuses?: number[]): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${API_BASE}${path}`, init);
  } catch (cause) {
    if (cause instanceof DOMException && cause.name === "AbortError") throw cause;
    throw new ApiError(0, "network_error", "Backend unreachable — is the API server running?");
  }

  const body: unknown = await response.json().catch(() => null);

  if (response.ok || acceptStatuses?.includes(response.status)) {
    return body as T;
  }
  if (isErrorBody(body)) {
    // a rotated or revoked token: forget it, the operator signs in again
    if (body.error.code === "admin_token_invalid") clearOperatorToken();
    throw new ApiError(
      response.status,
      body.error.code,
      body.error.message,
      body.error.request_id,
      body.error.details ?? [],
    );
  }
  throw new ApiError(response.status, "http_error", `Request failed with HTTP ${response.status}`);
}
