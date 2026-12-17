import { beforeEach, describe, expect, it, vi } from "vitest";

const getSession = vi.fn();
const refreshSession = vi.fn();
const signOut = vi.fn();
vi.mock("@/lib/supabase/client", () => ({
  getSupabaseBrowser: () => ({ auth: { getSession, refreshSession, signOut } }),
}));

import { apiFetch, ApiError, describeError, invalidateTokenCache } from "@/lib/api/client";

function respond(status: number, body?: unknown) {
  return new Response(body === undefined ? null : JSON.stringify(body), { status });
}

describe("apiFetch", () => {
  const fetchMock = vi.fn();
  beforeEach(() => {
    invalidateTokenCache();
    fetchMock.mockReset();
    getSession.mockReset();
    refreshSession.mockReset();
    signOut.mockReset().mockResolvedValue({ error: null });
    getSession.mockResolvedValue({ data: { session: { access_token: "tok-123" } } });
    vi.stubGlobal("fetch", fetchMock);
  });

  it("sends the bearer token to the configured API and skips empty query params", async () => {
    fetchMock.mockResolvedValue(respond(200, { ok: true }));
    const result = await apiFetch("/leads", { query: { status: "new", q: "", limit: 20, offset: 0 } });
    expect(result).toEqual({ ok: true });
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("http://api.test/api/v1/leads?status=new&limit=20&offset=0");
    expect(init.headers.Authorization).toBe("Bearer tok-123");
    expect(init.headers["Content-Type"]).toBeUndefined();
  });

  it("sends JSON bodies", async () => {
    fetchMock.mockResolvedValue(respond(200, {}));
    await apiFetch("/leads/1", { method: "PATCH", body: { status: "lost" } });
    const [, init] = fetchMock.mock.calls[0];
    expect(init.method).toBe("PATCH");
    expect(init.headers["Content-Type"]).toBe("application/json");
    expect(init.body).toBe('{"status":"lost"}');
  });

  it("does not call the API when signed out", async () => {
    vi.stubGlobal("location", { pathname: "/login", replace: vi.fn() });
    getSession.mockResolvedValue({ data: { session: null } });
    await expect(apiFetch("/me")).rejects.toMatchObject({ status: 401, code: "session_expired" });
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("maps the API error envelope to ApiError with field details", async () => {
    fetchMock.mockResolvedValue(
      respond(422, {
        error: {
          code: "validation_error",
          message: "Invalid request",
          details: [{ field: "name", message: "too short" }],
        },
      }),
    );
    const error = await apiFetch("/x").catch((e) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({ status: 422, code: "validation_error" });
    expect(describeError(error)).toBe("name: too short");
  });

  it("copes with non-JSON error bodies", async () => {
    fetchMock.mockResolvedValue(new Response("<html>bad gateway</html>", { status: 502 }));
    await expect(apiFetch("/x")).rejects.toMatchObject({ status: 502, code: "http_502" });
  });

  it("reports network failures distinctly", async () => {
    fetchMock.mockRejectedValue(new TypeError("Failed to fetch"));
    const error = await apiFetch("/x").catch((e) => e);
    expect(error).toMatchObject({ status: 0, code: "network_error" });
  });

  it("returns undefined for 204", async () => {
    fetchMock.mockResolvedValue(new Response(null, { status: 204 }));
    await expect(apiFetch("/conversations/1/read", { method: "POST" })).resolves.toBeUndefined();
  });

  it("never shows raw internal error text", () => {
    expect(describeError(new Error("secret internals"))).toBe("Something went wrong. Please try again.");
  });

  it("refreshes an expired session once and retries the request with the new token", async () => {
    fetchMock.mockResolvedValueOnce(respond(401, { error: { code: "unauthorized", message: "expired" } }));
    fetchMock.mockResolvedValueOnce(respond(200, { ok: true }));
    refreshSession.mockResolvedValue({ data: { session: { access_token: "fresh-token" } }, error: null });
    expect(await apiFetch("/leads")).toEqual({ ok: true });
    expect(refreshSession).toHaveBeenCalledTimes(1);
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(fetchMock.mock.calls[1][1].headers.Authorization).toBe("Bearer fresh-token");
  });

  it("does not loop: a second 401 after refreshing ends the session", async () => {
    const assign = vi.fn(); // (location.replace)
    vi.stubGlobal("location", { pathname: "/leads", replace: assign });
    fetchMock.mockResolvedValue(respond(401, { error: { code: "unauthorized", message: "no" } }));
    refreshSession.mockResolvedValue({ data: { session: { access_token: "fresh" } }, error: null });
    await expect(apiFetch("/leads")).rejects.toMatchObject({ code: "session_expired" });
    expect(fetchMock).toHaveBeenCalledTimes(2); // the original and ONE retry, never more
    expect(refreshSession).toHaveBeenCalledTimes(1);
    expect(signOut).toHaveBeenCalledWith({ scope: "local" });
    expect(assign).toHaveBeenCalledWith("/login?next=%2Fleads");
  });

  it("signs the person out when the session cannot be refreshed (revoked or expired)", async () => {
    const assign = vi.fn(); // (location.replace)
    vi.stubGlobal("location", { pathname: "/dashboard", replace: assign });
    fetchMock.mockResolvedValue(respond(401));
    refreshSession.mockResolvedValue({ data: { session: null }, error: { message: "refresh_token_not_found" } });
    await expect(apiFetch("/leads")).rejects.toMatchObject({ status: 401, code: "session_expired" });
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(assign).toHaveBeenCalled();
  });

  it("shares one refresh between requests that fail together", async () => {
    fetchMock.mockImplementation(async (_url, init) =>
      init.headers.Authorization === "Bearer fresh" ? respond(200, { ok: 1 }) : respond(401),
    );
    refreshSession.mockResolvedValue({ data: { session: { access_token: "fresh" } }, error: null });
    await Promise.all([apiFetch("/a"), apiFetch("/b"), apiFetch("/c")]);
    expect(refreshSession).toHaveBeenCalledTimes(1);
  });

  it("goes to sign-in without calling the API when there is no session at all", async () => {
    const assign = vi.fn(); // (location.replace)
    vi.stubGlobal("location", { pathname: "/leads", replace: assign });
    getSession.mockResolvedValue({ data: { session: null } });
    await expect(apiFetch("/leads")).rejects.toMatchObject({ code: "session_expired" });
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("does not treat other errors as a signed-out user", async () => {
    fetchMock.mockResolvedValue(respond(403, { error: { code: "insufficient_role", message: "no" } }));
    await expect(apiFetch("/audit")).rejects.toMatchObject({ status: 403 });
    expect(refreshSession).not.toHaveBeenCalled();
  });
});
