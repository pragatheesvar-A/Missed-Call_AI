"""Post-deploy smoke test against a running API (staging or production). Read-only: it creates no data.

    python -m scripts.smoke_test https://api.example.com --origin https://app.example.com

Checks that the deployment is up, talks to its database, sends the security headers, hides its docs,
refuses unauthenticated and unsigned requests, and does not grant CORS to strangers. It does NOT prove
that provider integrations (Meta, Exotel, Razorpay, Google, Anthropic) work with your real accounts:
those need the manual steps in docs/PRODUCTION.md. Exit code 1 if any check fails.
"""

import argparse
import sys

import httpx

RESULTS: list[tuple[bool, str]] = []


def check(ok: bool, name: str, detail: str = "") -> None:
    RESULTS.append((ok, name))
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f"  ({detail})" if detail and not ok else ""))


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("base_url", help="e.g. https://api.example.com")
    parser.add_argument(
        "--origin",
        help="your web app origin, e.g. https://app.example.com (enables the CORS checks)",
    )
    parser.add_argument("--allow-http", action="store_true", help="for a local run only")
    args = parser.parse_args()
    base = args.base_url.rstrip("/")
    if not base.startswith("https://") and not args.allow_http:
        print("Refusing to test a non-https URL (use --allow-http for a local run).")
        return 2

    with httpx.Client(base_url=base, timeout=20.0, follow_redirects=False) as c:
        r = c.get("/healthz")
        check(
            r.status_code == 200 and r.json() == {"status": "ok"},
            "liveness /healthz",
            f"{r.status_code}",
        )
        r = c.get("/readyz")
        check(
            r.status_code == 200,
            "readiness /readyz (database reachable)",
            f"{r.status_code} {r.text[:80]}",
        )

        h = c.get("/healthz").headers
        for name in ("x-content-type-options", "x-frame-options", "referrer-policy"):
            check(name in h, f"header {name} present")
        if base.startswith("https://"):
            check(
                "max-age" in h.get("strict-transport-security", ""),
                "header strict-transport-security present",
            )
            check(
                "default-src 'none'" in h.get("content-security-policy", ""),
                "API content-security-policy present",
            )
        check("server" not in h, "no Server banner")
        check(bool(h.get("x-request-id")), "X-Request-Id returned")

        for path in ("/docs", "/openapi.json", "/redoc"):
            r = c.get(path)
            check(r.status_code == 404, f"{path} is not exposed", f"{r.status_code}")

        for path in ("/api/v1/me", "/api/v1/leads", "/api/v1/billing/subscription"):
            r = c.get(path)
            check(
                r.status_code == 401, f"GET {path} without a token is refused", f"{r.status_code}"
            )
        r = c.get("/api/v1/leads", headers={"Authorization": "Bearer not.a.jwt"})
        check(r.status_code == 401, "a garbage token is refused", f"{r.status_code}")
        check(
            r.headers.get("cache-control") == "no-store",
            "API responses are Cache-Control: no-store",
        )

        r = c.post(
            "/api/webhooks/whatsapp", content=b"{}", headers={"content-type": "application/json"}
        )
        check(
            r.status_code in (401, 403),
            "WhatsApp webhook rejects an unsigned request",
            f"{r.status_code}",
        )
        r = c.post(
            "/api/webhooks/razorpay", content=b"{}", headers={"content-type": "application/json"}
        )
        check(
            r.status_code in (400, 401, 403),
            "Razorpay webhook rejects an unsigned request",
            f"{r.status_code}",
        )
        r = c.post(
            "/api/webhooks/telephony/exotel", data={"CallSid": "smoke", "Status": "missed-call"}
        )
        check(
            r.status_code in (401, 403, 404),
            "Exotel webhook rejects a request without the token",
            f"{r.status_code}",
        )
        r = c.post("/api/v1/businesses", content=b"x" * 2_000_000)
        check(r.status_code in (401, 413), "an oversized body is not processed", f"{r.status_code}")

        if args.origin:
            r = c.options(
                "/api/v1/leads",
                headers={
                    "Origin": args.origin,
                    "Access-Control-Request-Method": "GET",
                    "Access-Control-Request-Headers": "authorization",
                },
            )
            check(
                r.headers.get("access-control-allow-origin") == args.origin,
                "CORS allows your web origin",
                f"{r.status_code}",
            )
            r = c.options(
                "/api/v1/leads",
                headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "GET"},
            )
            check(
                "access-control-allow-origin" not in r.headers, "CORS does not allow other origins"
            )

    failed = [name for ok, name in RESULTS if not ok]
    print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} checks passed")
    if failed:
        print("FAILED:\n  - " + "\n  - ".join(failed))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
