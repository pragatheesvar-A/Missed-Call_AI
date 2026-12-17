import { getEnv } from "@/lib/env";
import { clearSessionCache } from "@/lib/session-cache";
import { getSupabaseBrowser } from "@/lib/supabase/client";

export interface FieldError {
  field: string;
  message: string;
}

export class ApiError extends Error {
  constructor(
    public readonly status: number,
    public readonly code: string,
    message: string,
    public readonly details: FieldError[] = [],
  ) {
    super(message);
    this.name = "ApiError";
  }
}

type Query = Record<string, string | number | boolean | null | undefined>;

export interface RequestOptions {
  method?: "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
  body?: unknown;
  query?: Query;
  signal?: AbortSignal;
}

function buildUrl(path: string, query?: Query): string {
  const url = new URL(`${getEnv().apiBaseUrl}/api/v1${path}`);
  for (const [key, value] of Object.entries(query ?? {})) {
    if (value !== undefined && value !== null && value !== "") {
      url.searchParams.set(key, String(value));
    }
  }
  return url.toString();
}

async function toApiError(response: Response): Promise<ApiError> {
  try {
    const payload = await response.json();
    const error = payload?.error;
    if (error && typeof error.code === "string") {
      return new ApiError(
        response.status,
        error.code,
        error.message ?? "Request failed",
        error.details ?? [],
      );
    }
  } catch {
    // Non-JSON error body: fall through to the generic error.
  }
  return new ApiError(response.status, `http_${response.status}`, `Request failed (${response.status})`);
}

let refreshing: Promise<string | null> | null = null;

// Short-lived in-memory token cache so concurrent requests on the same page do not each
// call getSession() independently.  The cache is cleared on every refresh or sign-out so
// a stale token is never used beyond what Supabase's own layer would already allow.
let _tokenCache: { token: string; expiresMs: number } | null = null;

export function invalidateTokenCache(): void {
  _tokenCache = null;
}

async function getCachedToken(): Promise<string | null> {
  // Require at least 60 s of remaining validity to use the cache; 0 means no expiry info.
  if (_tokenCache && (_tokenCache.expiresMs === 0 || Date.now() < _tokenCache.expiresMs - 60_000)) {
    return _tokenCache.token;
  }
  const { data } = await getSupabaseBrowser().auth.getSession();
  const session = data.session;
  if (!session?.access_token) return null;
  _tokenCache = {
    token: session.access_token,
    expiresMs: session.expires_at ? session.expires_at * 1000 : 0,
  };
  return session.access_token;
}

/**
 * Asks the auth server for a fresh session (refresh tokens rotate: each is used once). Concurrent callers share
 * one request. Returns the new access token, or null when the session cannot be refreshed (revoked, expired).
 */
function refreshAccessToken(): Promise<string | null> {
  refreshing ??= (async () => {
    try {
      const { data, error } = await getSupabaseBrowser().auth.refreshSession();
      if (error || !data.session?.access_token) return null;
      _tokenCache = {
        token: data.session.access_token,
        expiresMs: data.session.expires_at ? data.session.expires_at * 1000 : 0,
      };
      return data.session.access_token;
    } catch {
      return null;
    } finally {
      refreshing = null; // callers already waiting hold the promise; the next 401 starts a new refresh
    }
  })();
  return refreshing;
}

async function endSession(): Promise<never> {
  invalidateTokenCache();
  try {
    await getSupabaseBrowser().auth.signOut({ scope: "local" });
  } catch {
    // Signing out is best effort: the redirect below is what protects the screen.
  }
  clearSessionCache();
  if (typeof window !== "undefined") {
    const path = window.location.pathname;
    // Never redirect away from public customer or auth routes — a race between
    // a dashboard in-flight request and a client-side navigation would otherwise
    // drop the customer on the business login page.
    const publicPrefixes = ["/login", "/signup", "/services", "/business/", "/pricing", "/terms", "/privacy", "/onboarding"];
    const isPublic = publicPrefixes.some((p) => path.startsWith(p));
    if (!isPublic) {
      window.location.replace(`/login?next=${encodeURIComponent(path)}`);
    }
  }
  throw new ApiError(401, "session_expired", "Your session has ended. Please sign in again.");
}

async function send(path: string, options: RequestOptions, token: string): Promise<Response> {
  try {
    return await fetch(buildUrl(path, options.query), {
      method: options.method ?? "GET",
      headers: {
        Authorization: `Bearer ${token}`,
        ...(options.body !== undefined ? { "Content-Type": "application/json" } : {}),
      },
      body: options.body !== undefined ? JSON.stringify(options.body) : undefined,
      signal: options.signal,
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") throw error;
    throw new ApiError(0, "network_error", "Cannot reach the API server. Make sure it is running on port 8010 (uvicorn app.main:app --port 8010 --reload) and try again.");
  }
}

/**
 * Calls the FastAPI backend with the current Supabase access token.
 * A 401 means the token expired or was revoked: the session is refreshed ONCE and the request retried ONCE.
 * If that fails too the person is signed out. There is no loop: a second 401 ends the session.
 */
export async function apiFetch<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const token = await getCachedToken();
  if (!token) return endSession();

  let response = await send(path, options, token);
  if (response.status === 401) {
    const fresh = await refreshAccessToken();
    if (!fresh) return endSession();
    response = await send(path, options, fresh);
    if (response.status === 401) return endSession();
  }

  if (!response.ok) throw await toApiError(response);
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

/**
 * Calls a public (unauthenticated) API endpoint. Used for the service directory and plan catalogue.
 */
export async function publicFetch<T>(path: string, query?: Query): Promise<T> {
  const url = new URL(`${getEnv().apiBaseUrl}/api/public${path}`);
  for (const [key, value] of Object.entries(query ?? {})) {
    if (value !== undefined && value !== null && value !== "") {
      url.searchParams.set(key, String(value));
    }
  }
  let response: Response;
  try {
    response = await fetch(url.toString(), { method: "GET" });
  } catch {
    throw new ApiError(0, "network_error", "Cannot reach the server.");
  }
  if (!response.ok) throw await toApiError(response);
  return (await response.json()) as T;
}

/** Human-friendly message, with per-field details when the API rejected the input. */
export function describeError(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.details.length > 0) {
      return error.details.map((d) => `${d.field}: ${d.message}`).join("; ");
    }
    // Missing configuration and a failing provider are different problems with different fixes.
    if (error.code === "ai_not_configured") {
      return "AI assistant setup is incomplete. An administrator needs to add the AI key to the server configuration and restart it.";
    }
    if (error.code === "ai_unavailable") return error.message || "AI service is temporarily unavailable. Please try again.";
    if (error.status >= 500 && error.code.startsWith("http_")) {
      return "The service is temporarily unavailable. Please try again in a moment.";
    }
    return error.message;
  }
  return "Something went wrong. Please try again.";
}
