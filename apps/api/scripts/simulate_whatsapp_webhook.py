"""Send a correctly signed WhatsApp webhook to a running API (as Meta would).

    python -m scripts.simulate_whatsapp_webhook --phone-number-id 123456789012345 \
        --from 919876543210 --text "My AC is not cooling"
    python -m scripts.simulate_whatsapp_webhook --status delivered --message-id wamid.XXXX \
        --phone-number-id 123456789012345
    python -m scripts.simulate_whatsapp_webhook --verify        # the GET handshake

The App Secret and verify token are read from WHATSAPP_APP_SECRET / WHATSAPP_VERIFY_TOKEN
(environment or apps/api/.env). Sending the same --message-id twice demonstrates idempotency.
"""

import argparse
import json
import sys
import time
import uuid

import httpx

from app.core.config import get_settings
from app.integrations.messaging.whatsapp_cloud import SIGNATURE_HEADER, sign


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument("--url", default="http://localhost:8010/api/webhooks/whatsapp")
    p.add_argument("--phone-number-id", default="")
    p.add_argument(
        "--from", dest="sender", default="919876543210", help="customer number, digits only"
    )
    p.add_argument("--text", default="Hi, my AC is not cooling")
    p.add_argument("--message-id", default=f"wamid.SIM{uuid.uuid4().hex[:20]}")
    p.add_argument("--status", choices=["sent", "delivered", "read", "failed"], default=None)
    p.add_argument("--verify", action="store_true", help="run the GET verification handshake")
    args = p.parse_args()
    settings = get_settings()

    if args.verify:
        token = settings.whatsapp_verify_token
        if token is None:
            print("WHATSAPP_VERIFY_TOKEN is not set", file=sys.stderr)
            return 2
        r = httpx.get(
            args.url,
            params={
                "hub.mode": "subscribe",
                "hub.verify_token": token.get_secret_value(),
                "hub.challenge": "1234567",
            },
        )
        print(r.status_code, r.text)
        return 0 if r.status_code == 200 and r.text == "1234567" else 1

    secret = settings.whatsapp_app_secret
    if secret is None or not args.phone_number_id:
        print("Set WHATSAPP_APP_SECRET and pass --phone-number-id", file=sys.stderr)
        return 2

    value: dict[str, object] = {
        "messaging_product": "whatsapp",
        "metadata": {"display_phone_number": "0", "phone_number_id": args.phone_number_id},
    }
    if args.status:
        value["statuses"] = [
            {
                "id": args.message_id,
                "status": args.status,
                "timestamp": str(int(time.time())),
                "recipient_id": args.sender,
            }
        ]
    else:
        value["contacts"] = [{"profile": {"name": "Simulated Customer"}, "wa_id": args.sender}]
        value["messages"] = [
            {
                "from": args.sender,
                "id": args.message_id,
                "timestamp": str(int(time.time())),
                "type": "text",
                "text": {"body": args.text},
            }
        ]
    body = json.dumps(
        {
            "object": "whatsapp_business_account",
            "entry": [{"id": "0", "changes": [{"field": "messages", "value": value}]}],
        }
    ).encode()
    r = httpx.post(
        args.url,
        content=body,
        headers={
            "Content-Type": "application/json",
            SIGNATURE_HEADER: sign(secret.get_secret_value(), body),
        },
        timeout=30,
    )
    print(r.status_code, r.text, f"(message id {args.message_id})")
    return 0 if r.status_code == 200 else 1


if __name__ == "__main__":
    raise SystemExit(main())
