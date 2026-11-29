import { describe, expect, it, vi } from "vitest";
import { ApiError, apiGet } from "./apiClient";

function stubResponse(body: unknown, status: number) {
  vi.stubGlobal(
    "fetch",
    vi.fn().mockResolvedValue(new Response(JSON.stringify(body), { status })),
  );
}

describe("apiGet", () => {
  it("returns parsed JSON on success", async () => {
    stubResponse({ value: 42 }, 200);
    await expect(apiGet<{ value: number }>("/x")).resolves.toEqual({ value: 42 });
  });

  it("maps the backend error envelope to ApiError", async () => {
    stubResponse(
      { error: { code: "not_found", message: "Missing", request_id: "r1", details: [] } },
      404,
    );
    const err = await apiGet("/x").catch((e: unknown) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect(err).toMatchObject({ status: 404, code: "not_found", requestId: "r1" });
  });

  it("accepts explicitly allowed non-2xx statuses as data", async () => {
    stubResponse({ status: "down" }, 503);
    await expect(apiGet("/health/ready", { acceptStatuses: [503] })).resolves.toEqual({
      status: "down",
    });
  });

  it("turns network failures into a network_error", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("Failed to fetch")));
    await expect(apiGet("/x")).rejects.toMatchObject({ code: "network_error", status: 0 });
  });
});
