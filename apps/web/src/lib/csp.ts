/**
 * Content-Security-Policy for the web app, built per request (a fresh nonce each time).
 *
 * - Scripts run only if they carry the request's nonce ('strict-dynamic' then lets those trusted scripts load
 *   others, e.g. Razorpay Checkout). No 'unsafe-inline' for scripts: an injected <script> cannot run.
 * - The browser may talk only to this site, the API, Supabase, Razorpay and Google Maps.
 * - Inline style *attributes* are allowed (three progress bars set a width); style elements need the nonce.
 *   A style attribute cannot execute code.
 *
 * Razorpay hosts: the Checkout script/iframe/API calls are on *.razorpay.com. That list comes from community
 * reports, not from Razorpay's own docs, so it is deliberately a wildcard: verify in a real test payment.
 * If Checkout is blocked the app falls back to Razorpay's hosted payment page (see billing/checkout.ts).
 */

export interface CspOptions {
  nonce: string;
  apiBaseUrl: string;
  supabaseUrl: string;
  isDev: boolean;
}

function origin(url: string): string {
  try {
    return new URL(url).origin;
  } catch {
    return "";
  }
}

export function buildCsp({ nonce, apiBaseUrl, supabaseUrl, isDev }: CspOptions): string {
  const api = origin(apiBaseUrl);
  const supabase = origin(supabaseUrl);
  const supabaseWs = supabase.replace(/^http/, "ws");
  const razorpay = "https://*.razorpay.com";
  // Google Maps JS (business map): tiles/markers come from googleapis/gstatic, data calls go to googleapis.
  const gmapsImg = ["https://maps.googleapis.com", "https://maps.gstatic.com", "https://*.googleapis.com", "https://*.gstatic.com"];
  const gmapsConnect = ["https://maps.googleapis.com"];

  const directives: Record<string, string[]> = {
    "default-src": ["'self'"],
    "script-src": ["'self'", `'nonce-${nonce}'`, "'strict-dynamic'", ...(isDev ? ["'unsafe-eval'"] : [])],
    "style-src": ["'self'", `'nonce-${nonce}'`, ...(isDev ? ["'unsafe-inline'"] : [])],
    "style-src-attr": ["'unsafe-inline'"],
    "img-src": ["'self'", "blob:", "data:", razorpay, ...gmapsImg],
    "font-src": ["'self'", "https://fonts.gstatic.com"],
    "connect-src": ["'self'", api, supabase, supabaseWs, razorpay, ...gmapsConnect, ...(isDev ? ["ws://localhost:*"] : [])].filter(Boolean),
    "frame-src": [razorpay],
    "object-src": ["'none'"],
    "base-uri": ["'self'"],
    "form-action": ["'self'"],
    "frame-ancestors": ["'none'"],
  };
  const parts = Object.entries(directives).map(([name, values]) => `${name} ${values.join(" ")}`);
  if (!isDev) parts.push("upgrade-insecure-requests");
  return parts.join("; ");
}

/** A new unguessable nonce per request. */
export function newNonce(): string {
  return btoa(crypto.randomUUID());
}
