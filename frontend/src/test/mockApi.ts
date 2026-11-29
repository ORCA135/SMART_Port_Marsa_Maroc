import { vi } from "vitest";

export interface MockRequest {
  url: string;
  method: string;
  body: unknown;
}

type Handler = (req: MockRequest) => unknown;
/** [method, url pattern, handler]; the first match wins. Unmatched requests get a 404 envelope. */
export type Route = [string, RegExp, Handler | unknown];

export const json = (body: unknown, status = 200) =>
  new Response(body === null ? null : JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });

/** Error envelope exactly as the backend produces it. */
export class ApiReply {
  readonly status: number;
  readonly body: unknown;
  constructor(status: number, body: unknown) {
    this.status = status;
    this.body = body;
  }
}

export function apiError(status: number, code: string, message: string, details: unknown[] = []) {
  return new ApiReply(status, { error: { code, message, request_id: "test-req", details } });
}

export const page = <T>(items: T[]) => ({ items, total: items.length, limit: 50, offset: 0 });

export function mockApi(routes: Route[]) {
  const calls: MockRequest[] = [];
  const fetchMock = vi.fn(async (input: string, init: RequestInit = {}) => {
    const method = (init.method ?? "GET").toUpperCase();
    const raw = init.body;
    let body: unknown = raw;
    if (typeof raw === "string") {
      try {
        body = JSON.parse(raw);
      } catch {
        body = raw;
      }
    }
    const req = { url: input, method, body };
    calls.push(req);
    for (const [m, pattern, handler] of routes) {
      if (m === method && pattern.test(input)) {
        const out = typeof handler === "function" ? (handler as Handler)(req) : handler;
        if (out instanceof ApiReply) return json(out.body, out.status);
        if (out === null && method === "DELETE") return new Response(null, { status: 204 });
        return json(out, method === "POST" ? 201 : 200);
      }
    }
    return json({ error: { code: "not_found", message: `no mock for ${method} ${input}`, details: [] } }, 404);
  });
  vi.stubGlobal("fetch", fetchMock);
  return { fetchMock, calls };
}

export const HEALTH = {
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

export function dataset(id: number, extra: Record<string, unknown> = {}) {
  return {
    id, name: `ds-${id}`, description: null, kind: "SYNTHETIC", profile: "normal", random_seed: 42,
    generator_version: "synthetic/1", start_time: "2026-01-05T00:00:00Z", horizon_hours: 720,
    is_baseline: false, is_locked: false, modified_after_generation: false, validation_status: "VALID",
    validated_at: "2026-11-28T10:00:00Z", created_at: "2026-11-28T10:00:00Z", ...extra,
  };  // prettier-ignore
}
