import { createServerClient } from "@supabase/ssr";
import { NextResponse, type NextRequest } from "next/server";
import { getEnv } from "@/lib/env";

/**
 * Paths that are publicly accessible without any session (both audiences).
 * The landing page "/" is handled separately below.
 */
const PUBLIC_PATHS = [
  "/login", "/signup", "/verify", "/forgot-password", "/reset-password",
  "/auth", "/pricing", "/terms", "/privacy",
];

/**
 * Customer-portal paths that require a customer session.
 * Unauthenticated visitors are sent to /services/login (not /login).
 */
const CUSTOMER_AUTH_PATHS = ["/services/welcome", "/services/home"];

/**
 * Customer-portal paths that are public (no session required).
 * Anything under /services or /business not in CUSTOMER_AUTH_PATHS falls here.
 */
function isCustomerPath(pathname: string): boolean {
  return pathname.startsWith("/services") || pathname.startsWith("/business");
}

export function isCustomerAuthPath(pathname: string): boolean {
  return CUSTOMER_AUTH_PATHS.some((p) => pathname === p || pathname.startsWith(`${p}/`));
}

export function isPublicPath(pathname: string): boolean {
  if (pathname === "/") return true; // the landing page
  return PUBLIC_PATHS.some((p) => pathname === p || pathname.startsWith(`${p}/`));
}

/**
 * Refreshes the Supabase session cookie and gates routes:
 *
 * - Unauthenticated requests to customer-auth routes (/services/welcome, /services/home)
 *   are redirected to /services/login.
 * - Unauthenticated requests to business-owner routes (everything else not public) are
 *   redirected to /login.
 * - /services/* public discovery pages (login, signup, directory, business profiles) pass
 *   through without requiring any session.
 * - Signed-in users visiting /login or /signup are redirected to /dashboard.
 *
 * Authorization (business membership, row ownership) is enforced by the API and the DB; this
 * is navigation-level gating only.
 */
export async function updateSession(request: NextRequest, requestHeaders?: Headers): Promise<NextResponse> {
  const { supabaseUrl, supabaseAnonKey } = getEnv();
  const forward = () => NextResponse.next(requestHeaders ? { request: { headers: requestHeaders } } : { request });
  let response = forward();

  const supabase = createServerClient(supabaseUrl, supabaseAnonKey, {
    cookies: {
      getAll: () => request.cookies.getAll(),
      setAll: (list) => {
        list.forEach(({ name, value }) => request.cookies.set(name, value));
        response = forward();
        list.forEach(({ name, value, options }) => response.cookies.set(name, value, options));
      },
    },
  });

  // getUser() validates the token with the auth server (getSession() alone would trust the cookie).
  const {
    data: { user },
  } = await supabase.auth.getUser();
  const { pathname } = request.nextUrl;

  if (!user) {
    if (isCustomerAuthPath(pathname)) {
      // Customer-only route: unauthenticated → customer login (not business login).
      const url = request.nextUrl.clone();
      url.pathname = "/services/login";
      url.search = `?next=${encodeURIComponent(pathname)}`;
      return NextResponse.redirect(url);
    }
    if (!isPublicPath(pathname) && !isCustomerPath(pathname)) {
      // Business-owner route: unauthenticated → business login.
      const url = request.nextUrl.clone();
      url.pathname = "/login";
      url.search = pathname === "/" ? "" : `?next=${encodeURIComponent(pathname)}`;
      return NextResponse.redirect(url);
    }
  }

  if (user && (pathname === "/login" || pathname === "/signup")) {
    // Authenticated business owner visiting auth pages → go to dashboard.
    const url = request.nextUrl.clone();
    url.pathname = "/dashboard";
    url.search = "";
    return NextResponse.redirect(url);
  }

  return response;
}
