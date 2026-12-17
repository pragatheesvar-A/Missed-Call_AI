"""Send an Exotel-style missed-call webhook to a running API (no Exotel account needed).

    python -m scripts.simulate_exotel_webhook --to 08041234567 --caller 09876543210
    python -m scripts.simulate_exotel_webhook --to 08041234567 --status no-answer --style passthru
    python -m scripts.simulate_exotel_webhook --to 08041234567 --call-sid abc123   # send twice = idempotent

--to must be the number saved in Settings -> Phone & missed calls. The secret token is read from
EXOTEL_WEBHOOK_TOKEN (environment or apps/api/.env) and sent as ?token=..., exactly as Exotel would
call the URL you configure in its dashboard. The payloads use the field names of Exotel's documented
Missed Call webhook (default) or Passthru-style parameters.
"""

import argparse
import sys
import uuid

import httpx

from app.core.config import get_settings


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument("--url", default="http://localhost:8010/api/webhooks/telephony/exotel")
    p.add_argument("--to", required=True, help="the business's number (your ExoPhone)")
    p.add_argument("--caller", default="09876543210")
    p.add_argument("--call-sid", default=f"sim{uuid.uuid4().hex[:20]}")
    p.add_argument(
        "--status",
        default="missed-call",
        help="missed-call | no-answer | busy | completed | failed",
    )
    p.add_argument("--style", choices=["missed-call", "passthru"], default="missed-call")
    p.add_argument("--method", choices=["POST", "GET"], default="POST")
    p.add_argument("--wrong-token", action="store_true", help="send a bad token (expect 401)")
    args = p.parse_args()

    token = get_settings().exotel_webhook_token
    if token is None:
        print("EXOTEL_WEBHOOK_TOKEN is not set", file=sys.stderr)
        return 2

    if args.style == "missed-call":
        fields = {
            "CallSid": args.call_sid,
            "From": args.caller,
            "To": args.to,
            "Status": args.status,
            "DateCreated": "2026-09-20 10:00:00",
        }
    else:
        fields = {
            "CallSid": args.call_sid,
            "CallFrom": args.caller,
            "CallTo": args.to,
            "Direction": "incoming",
            "CallStatus": args.status,
            "CurrentTime": "2026-09-20 10:00:00",
        }
    params = {"token": "wrong" if args.wrong_token else token.get_secret_value()}
    if args.method == "GET":
        r = httpx.get(args.url, params={**params, **fields}, timeout=30)
    else:
        r = httpx.post(
            args.url, params=params, data=fields, timeout=30
        )  # form-encoded, like Exotel
    print(r.status_code, r.text, f"(CallSid {args.call_sid})")
    return 0 if r.status_code == 200 else 1


if __name__ == "__main__":
    raise SystemExit(main())
