import type { NextRequest } from "next/server";
import { buildCsp, newNonce } from "@/lib/csp";
import { getEnv } from "@/lib/env";
import { updateSession } from "@/lib/supabase/proxy";

export async function proxy(request: NextRequest) {
  const { apiBaseUrl, supabaseUrl } = getEnv();
  const nonce = newNonce();
  const csp = buildCsp({ nonce, apiBaseUrl, supabaseUrl, isDev: process.env.NODE_ENV === "development" });

  // Next.js reads the nonce from the request's CSP header while rendering and stamps it on its own scripts.
  const requestHeaders = new Headers(request.headers);
  requestHeaders.set("x-nonce", nonce);
  requestHeaders.set("Content-Security-Policy", csp);

  const response = await updateSession(request, requestHeaders);
  response.headers.set("Content-Security-Policy", csp);
  return response;
}

export const config = {
  // Everything except static assets and prefetches.
  matcher: [
    {
      source: "/((?!_next/static|_next/image|favicon.ico|.*\\.(?:svg|png|jpg|jpeg|gif|webp|ico)$).*)",
      missing: [
        { type: "header", key: "next-router-prefetch" },
        { type: "header", key: "purpose", value: "prefetch" },
      ],
    },
  ],
};
