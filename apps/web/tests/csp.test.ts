import { describe, expect, it } from "vitest";
import { buildCsp, newNonce } from "@/lib/csp";

const base = { nonce: "abc123", apiBaseUrl: "https://api.example.com/", supabaseUrl: "https://proj.supabase.co", isDev: false };

function directive(csp: string, name: string): string[] {
  const found = csp.split("; ").find((d) => d.startsWith(`${name} `));
  return found ? found.slice(name.length + 1).split(" ") : [];
}

describe("content security policy", () => {
  it("only lets scripts with this request's nonce run, and never allows inline or eval in production", () => {
    const scripts = directive(buildCsp(base), "script-src");
    expect(scripts).toContain("'nonce-abc123'");
    expect(scripts).toContain("'strict-dynamic'");
    expect(scripts).not.toContain("'unsafe-inline'");
    expect(scripts).not.toContain("'unsafe-eval'");
  });

  it("allows eval only in development (React uses it for debugging there)", () => {
    expect(directive(buildCsp({ ...base, isDev: true }), "script-src")).toContain("'unsafe-eval'");
  });

  it("forbids framing, plugins and foreign form posts", () => {
    const csp = buildCsp(base);
    expect(directive(csp, "frame-ancestors")).toEqual(["'none'"]);
    expect(directive(csp, "object-src")).toEqual(["'none'"]);
    expect(directive(csp, "base-uri")).toEqual(["'self'"]);
    expect(directive(csp, "form-action")).toEqual(["'self'"]);
    expect(csp).toContain("upgrade-insecure-requests");
  });

  it("limits network calls to this site, the API, Supabase, Razorpay and Google Maps", () => {
    const connect = directive(buildCsp(base), "connect-src");
    expect(connect).toEqual(
      expect.arrayContaining(["'self'", "https://api.example.com", "https://proj.supabase.co", "wss://proj.supabase.co"]),
    );
    expect(connect).not.toContain("*");
    expect(connect.filter((c) => c.startsWith("http") && !c.includes("razorpay") && !c.includes("example") && !c.includes("supabase"))).toEqual(["https://maps.googleapis.com"]);
  });

  it("does not let scripts load from arbitrary hosts", () => {
    expect(buildCsp(base)).not.toMatch(/script-src[^;]*\*/);
  });

  it("generates a different unguessable nonce each time", () => {
    const nonces = new Set(Array.from({ length: 50 }, () => newNonce()));
    expect(nonces.size).toBe(50);
    expect([...nonces][0].length).toBeGreaterThanOrEqual(24);
  });

  it("tolerates a malformed URL without throwing or opening the policy up", () => {
    const csp = buildCsp({ ...base, apiBaseUrl: "not a url" });
    expect(directive(csp, "connect-src")).not.toContain("");
    expect(csp).not.toContain("undefined");
  });
});
