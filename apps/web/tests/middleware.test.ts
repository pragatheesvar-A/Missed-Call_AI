/**
 * Proxy (middleware) route-protection logic tests.
 *
 * Tests cover:
 * - isPublicPath helper (pure function, no mocks needed)
 * - isCustomerAuthPath helper (pure function)
 * - updateSession() redirect decisions via mocked Supabase auth and NextResponse
 */

import { describe, expect, it, vi, beforeEach } from "vitest";

// ── Mock next/server before any imports that use it ──────────────────────

const mockRedirect = vi.fn((url: URL | string) => ({
  status: 307,
  headers: new Map([["location", url.toString()]]),
}));

// Pass-through mock — updateSession returns this when no redirect is needed.
const passThrough = { status: 200, headers: new Map() };
const mockNext = vi.fn(() => passThrough);

vi.mock("next/server", () => {
  class MockNextResponse {
    status: number;
    headers: Map<string, string>;
    cookies = { set: vi.fn(), get: vi.fn() };

    constructor(status: number, headers: Map<string, string>) {
      this.status = status;
      this.headers = headers;
    }

    static next = mockNext;
    static redirect = mockRedirect;
  }

  class MockNextRequest {
    nextUrl: URL & { clone: () => URL };
    cookies = { getAll: () => [], set: vi.fn() };
    headers = new Map();

    constructor(url: URL | string) {
      const u = new URL(url.toString());
      this.nextUrl = Object.assign(u, { clone: () => new URL(u.href) });
    }
  }

  return { NextResponse: MockNextResponse, NextRequest: MockNextRequest };
});

// ── Mock Supabase SSR ────────────────────────────────────────────────────

const mockGetUser = vi.fn();

vi.mock("@supabase/ssr", () => ({
  createServerClient: vi.fn(() => ({
    auth: { getUser: mockGetUser },
  })),
}));

// Imports AFTER mocks.
const { updateSession, isPublicPath, isCustomerAuthPath } = await import(
  "@/lib/supabase/proxy"
);

const { NextRequest } = await import("next/server");

// ── Helpers ──────────────────────────────────────────────────────────────

function makeRequest(path: string) {
  return new NextRequest(new URL(`http://localhost${path}`));
}

function withUser() {
  mockGetUser.mockResolvedValue({ data: { user: { id: "uid-123" } } });
}

function withoutUser() {
  mockGetUser.mockResolvedValue({ data: { user: null } });
}

// ── isPublicPath ─────────────────────────────────────────────────────────

describe("isPublicPath", () => {
  it("is true for /", () => expect(isPublicPath("/")).toBe(true));

  it.each(["/login", "/signup", "/verify", "/forgot-password", "/reset-password",
    "/auth", "/auth/callback", "/pricing", "/terms", "/privacy", "/reset-password/confirm"])(
    "is true for %s",
    (p) => expect(isPublicPath(p)).toBe(true),
  );

  it.each(["/dashboard", "/leads", "/conversations", "/appointments", "/analytics",
    "/ai-voice", "/calls", "/billing", "/settings", "/onboarding", "/help"])(
    "is false for owner route %s",
    (p) => expect(isPublicPath(p)).toBe(false),
  );
});

// ── isCustomerAuthPath ───────────────────────────────────────────────────

describe("isCustomerAuthPath", () => {
  it.each(["/services/welcome", "/services/home", "/services/home/profile"])(
    "is true for %s",
    (p) => expect(isCustomerAuthPath(p)).toBe(true),
  );

  it.each(["/services", "/services/login", "/services/signup",
    "/services/coimbatore/ac-repair", "/business/my-shop",
    "/dashboard", "/leads"])(
    "is false for %s",
    (p) => expect(isCustomerAuthPath(p)).toBe(false),
  );
});

// ── owner routes: unauthenticated ────────────────────────────────────────

describe("owner routes without session", () => {
  beforeEach(() => { withoutUser(); mockRedirect.mockClear(); mockNext.mockClear(); });

  it.each(["/dashboard", "/dashboard/overview", "/leads", "/leads/abc",
    "/conversations", "/appointments", "/analytics", "/ai-voice",
    "/calls", "/billing", "/settings", "/onboarding"])(
    "redirects %s to /login",
    async (path) => {
      await updateSession(makeRequest(path));
      expect(mockRedirect).toHaveBeenCalledOnce();
      const target = new URL(mockRedirect.mock.calls[0][0].toString());
      expect(target.pathname).toBe("/login");
    },
  );

  it("preserves the intended path as ?next=", async () => {
    await updateSession(makeRequest("/leads/abc-123"));
    const target = new URL(mockRedirect.mock.calls[0][0].toString());
    expect(target.searchParams.get("next")).toContain("/leads");
  });

  it("does NOT redirect owner routes to /services/login", async () => {
    await updateSession(makeRequest("/dashboard"));
    const target = new URL(mockRedirect.mock.calls[0][0].toString());
    expect(target.pathname).not.toBe("/services/login");
  });
});

// ── owner routes: authenticated ──────────────────────────────────────────

describe("owner routes with session", () => {
  beforeEach(() => { withUser(); mockRedirect.mockClear(); mockNext.mockClear(); });

  it.each(["/dashboard", "/leads", "/conversations", "/settings"])(
    "passes %s through without redirect",
    async (path) => {
      await updateSession(makeRequest(path));
      expect(mockRedirect).not.toHaveBeenCalled();
    },
  );
});

// ── customer-auth routes: unauthenticated ────────────────────────────────

describe("customer-auth routes without session", () => {
  beforeEach(() => { withoutUser(); mockRedirect.mockClear(); });

  it.each(["/services/welcome", "/services/home"])(
    "redirects %s to /services/login",
    async (path) => {
      await updateSession(makeRequest(path));
      expect(mockRedirect).toHaveBeenCalledOnce();
      const target = new URL(mockRedirect.mock.calls[0][0].toString());
      expect(target.pathname).toBe("/services/login");
    },
  );

  it("does NOT redirect customer-auth routes to /login", async () => {
    await updateSession(makeRequest("/services/welcome"));
    const target = new URL(mockRedirect.mock.calls[0][0].toString());
    expect(target.pathname).not.toBe("/login");
  });

  it("includes ?next= for the intended customer route", async () => {
    await updateSession(makeRequest("/services/welcome"));
    const target = new URL(mockRedirect.mock.calls[0][0].toString());
    expect(target.searchParams.get("next")).toContain("/services/welcome");
  });
});

// ── customer-auth routes: authenticated ──────────────────────────────────

describe("customer-auth routes with session", () => {
  beforeEach(() => { withUser(); mockRedirect.mockClear(); });

  it.each(["/services/welcome", "/services/home"])("passes %s through", async (path) => {
    await updateSession(makeRequest(path));
    expect(mockRedirect).not.toHaveBeenCalled();
  });
});

// ── public service-discovery routes: always pass through ─────────────────

describe("public customer discovery routes — no session needed", () => {
  beforeEach(() => { withoutUser(); mockRedirect.mockClear(); });

  it.each([
    "/services",
    "/services/login",
    "/services/signup",
    "/services/coimbatore/ac-repair",
    "/services/chennai/plumbing",
    "/business/my-shop-slug",
  ])("passes %s through without redirect", async (path) => {
    await updateSession(makeRequest(path));
    expect(mockRedirect).not.toHaveBeenCalled();
  });
});

// ── public paths: always accessible ─────────────────────────────────────

describe("public paths pass through regardless of session", () => {
  it.each(["/", "/pricing", "/terms", "/privacy", "/auth/callback", "/forgot-password"])(
    "passes %s through without session",
    async (path) => {
      withoutUser();
      mockRedirect.mockClear();
      await updateSession(makeRequest(path));
      expect(mockRedirect).not.toHaveBeenCalled();
    },
  );
});

// ── authenticated user is redirected away from business auth pages ────────

describe("authenticated users are redirected away from /login and /signup", () => {
  beforeEach(() => { withUser(); mockRedirect.mockClear(); });

  it("redirects /login → /dashboard", async () => {
    await updateSession(makeRequest("/login"));
    expect(mockRedirect).toHaveBeenCalledOnce();
    const target = new URL(mockRedirect.mock.calls[0][0].toString());
    expect(target.pathname).toBe("/dashboard");
  });

  it("redirects /signup → /dashboard", async () => {
    await updateSession(makeRequest("/signup"));
    expect(mockRedirect).toHaveBeenCalledOnce();
    const target = new URL(mockRedirect.mock.calls[0][0].toString());
    expect(target.pathname).toBe("/dashboard");
  });

  it("does NOT redirect authenticated user from /services/login", async () => {
    await updateSession(makeRequest("/services/login"));
    expect(mockRedirect).not.toHaveBeenCalled();
  });
});
