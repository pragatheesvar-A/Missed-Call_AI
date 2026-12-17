"""Send a correctly signed, simulated missed-call webhook to a running API.

    python -m scripts.simulate_missed_call --business-id <uuid>
    python -m scripts.simulate_missed_call --business-id <uuid> --phone +15550100123 \
        --call-id sim_abc
    python -m scripts.simulate_missed_call --business-id <uuid> --print-curl     # don't send

The signing secret is read from WEBHOOK_SIGNING_SECRET (environment or apps/api/.env).
Sending the same --call-id twice demonstrates idempotency.
"""

import argparse
import json
import secrets
import sys
import time
import urllib.error
import urllib.request
import uuid
from datetime import UTC, datetime

from app.core.config import get_settings
from app.integrations.telephony.simulated import SIGNATURE_HEADER, TIMESTAMP_HEADER, sign


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("--business-id", required=True)
    parser.add_argument("--phone", default=f"+1555010{secrets.randbelow(10_000):04d}")
    parser.add_argument("--call-id", default=f"sim_{uuid.uuid4().hex[:16]}")
    parser.add_argument("--status", default="missed")
    parser.add_argument("--duration", type=int, default=0)
    parser.add_argument("--url", default="http://localhost:8000")
    parser.add_argument("--print-curl", action="store_true", help="print a curl command and exit")
    args = parser.parse_args()

    secret = get_settings().webhook_signing_secret
    if secret is None:
        print("WEBHOOK_SIGNING_SECRET is not set", file=sys.stderr)
        return 2

    body = json.dumps(
        {
            "call_id": args.call_id,
            "business_id": args.business_id,
            "caller_phone": args.phone,
            "call_status": args.status,
            "timestamp": datetime.now(UTC).isoformat(timespec="seconds"),
            "duration": args.duration,
        },
        separators=(",", ":"),
    ).encode()
    timestamp = int(time.time())
    headers = {
        "Content-Type": "application/json",
        TIMESTAMP_HEADER: str(timestamp),
        SIGNATURE_HEADER: sign(secret.get_secret_value(), timestamp, body),
    }
    endpoint = f"{args.url.rstrip('/')}/api/webhooks/missed-call"

    print(f"POST {endpoint}")
    for name, value in headers.items():
        print(f"{name}: {value}")
    print(body.decode(), "\n")
    if args.print_curl:
        hdrs = " ".join(f"-H '{k}: {v}'" for k, v in headers.items())
        print(f"curl -i -X POST {hdrs} -d '{body.decode()}' {endpoint}")
        return 0

    request = urllib.request.Request(endpoint, data=body, headers=headers, method="POST")  # noqa: S310
    try:
        with urllib.request.urlopen(request, timeout=10) as response:  # noqa: S310
            print(f"HTTP {response.status}\n{response.read().decode()}")
    except urllib.error.HTTPError as exc:
        print(f"HTTP {exc.code}\n{exc.read().decode()}")
        return 1
    except urllib.error.URLError as exc:
        print(f"Could not reach {endpoint}: {exc.reason}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
