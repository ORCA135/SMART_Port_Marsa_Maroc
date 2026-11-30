import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";
import { canSendToken, operatorHeaders } from "../../services/apiClient";
import { useAccessStore } from "../../store/accessStore";
import { HEALTH, apiError, mockApi, page } from "../../test/mockApi";
import { renderApp } from "../../test/renderApp";

const TOKEN = "operator-secret-token-0123456789-abcdef";

function authHeader(init: unknown): string | undefined {
  const headers = (init as RequestInit | undefined)?.headers as Record<string, string> | undefined;
  return headers?.Authorization;
}

beforeEach(() => useAccessStore.setState({ token: null }));

describe("operator access", () => {
  it("is hidden when the deployment does not protect writes (local development)", async () => {
    mockApi([["GET", /\/health/, HEALTH], ["GET", /\/auth\/session/, { write_protection: false, authenticated: false }]]);
    renderApp("/");
    await screen.findByText("API online");
    expect(screen.queryByRole("button", { name: /operator sign-in/i })).toBeNull();
  });

  it("signs in with a verified token kept in memory only, and sends it on writes only", async () => {
    // a backend with write protection on: the session check answers according to the header
    const { fetchMock } = mockApi([]);
    fetchMock.mockImplementation(async (input: string, init: RequestInit = {}) => {
      const auth = authHeader(init);
      const json = (b: unknown, s = 200) => new Response(JSON.stringify(b), { status: s, headers: { "Content-Type": "application/json" } });
      if (input.includes("/auth/session")) {
        if (!auth) return json({ write_protection: true, authenticated: false, max_solver_time_s: 60, max_training_episodes: 40 });
        return auth === `Bearer ${TOKEN}`
          ? json({ write_protection: true, authenticated: true, max_solver_time_s: 60, max_training_episodes: 40 })
          : json(apiError(403, "admin_token_invalid", "The operator token is not valid.").body, 403);
      }
      if (input.includes("/health")) return json(HEALTH);
      if ((init.method ?? "GET") === "POST") return json({ id: 5, name: "m", kind: "MANUAL" }, 201);
      return json(page([]));
    });
    renderApp("/configuration");

    await userEvent.click(await screen.findByRole("button", { name: /operator sign-in/i }));
    const dialog = screen.getByRole("dialog", { name: "Operator sign-in" });
    // a wrong token is refused and not kept
    await userEvent.type(within(dialog).getByLabelText("Operator token"), "wrong-token");
    await userEvent.click(within(dialog).getByRole("button", { name: "Sign in" }));
    expect(await within(dialog).findByText("The operator token is not valid.")).toBeInTheDocument();
    expect(useAccessStore.getState().token).toBeNull();

    await userEvent.type(within(dialog).getByLabelText("Operator token"), TOKEN);
    await userEvent.click(within(dialog).getByRole("button", { name: "Sign in" }));
    expect(await screen.findByText("Operator")).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).toBeNull();

    // memory only: nothing in web storage
    const stored = JSON.stringify({ ...localStorage }) + JSON.stringify({ ...sessionStorage });
    expect(stored).not.toContain(TOKEN);

    const before = fetchMock.mock.calls.length;
    await userEvent.type(screen.getByLabelText("Dataset name"), "m");
    await userEvent.click(screen.getByRole("button", { name: "Create" }));
    await waitFor(() => expect(fetchMock.mock.calls.slice(before).some(([, i]) => (i as RequestInit)?.method === "POST")).toBe(true));
    for (const [url, init] of fetchMock.mock.calls.slice(before)) {
      const method = (init as RequestInit | undefined)?.method ?? "GET";
      expect(authHeader(init), `${method} ${url}`).toBe(method === "GET" ? undefined : `Bearer ${TOKEN}`);
    }

    await userEvent.click(screen.getByRole("button", { name: "Sign out" }));
    expect(useAccessStore.getState().token).toBeNull();
    expect(await screen.findByRole("button", { name: /operator sign-in/i })).toBeInTheDocument();
  });

  it("forgets a token the server rejects (rotated or revoked)", async () => {
    mockApi([
      ["GET", /\/health/, HEALTH],
      ["GET", /\/auth\/session/, { write_protection: true, authenticated: false }],
      ["GET", /\/datasets/, page([])],
      ["POST", /\/datasets$/, apiError(403, "admin_token_invalid", "The operator token is not valid.")],
    ]);
    useAccessStore.setState({ token: "old-token-old-token-old-token-0000" });
    renderApp("/configuration");
    await userEvent.type(await screen.findByLabelText("Dataset name"), "m");
    await userEvent.click(screen.getByRole("button", { name: "Create" }));
    expect(await screen.findByText("The operator token is not valid.")).toBeInTheDocument();
    expect(useAccessStore.getState().token).toBeNull();
  });

  it("never sends the token over plain HTTP to another host", () => {
    expect(canSendToken("https://api.example.org/api/v1")).toBe(true);
    expect(canSendToken("http://localhost:8000/api/v1")).toBe(true);
    expect(canSendToken("http://127.0.0.1:8000/api/v1")).toBe(true);
    expect(canSendToken("http://api.example.org/api/v1")).toBe(false);
    expect(operatorHeaders(null)).toEqual({});
    expect(operatorHeaders("abc")).toEqual({ Authorization: "Bearer abc" }); // jsdom: http://localhost
  });
});
