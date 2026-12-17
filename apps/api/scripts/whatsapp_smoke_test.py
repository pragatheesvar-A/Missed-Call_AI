"""Send ONE real message through Meta's WhatsApp Cloud API using your environment credentials.

    python -m scripts.whatsapp_smoke_test --phone-number-id <ID> --to +919876543210 --text "Hello"
    python -m scripts.whatsapp_smoke_test --phone-number-id <ID> --to +919876543210 \
        --template hello_world --language en_US

Use it first with Meta's free test number: it proves the access token, the phone number ID and (for
--template) the template payload shape work before you rely on them. It prints the outcome, never
your token. A free-text message only succeeds if the recipient messaged you in the last 24 hours;
otherwise Meta answers error 131047 and you must use --template.

Reads WHATSAPP_ACCESS_TOKEN, WHATSAPP_API_VERSION and WHATSAPP_API_BASE from the environment/.env.
"""

import argparse
import asyncio
import sys

from app.core.config import get_settings
from app.integrations.messaging.base import MessagingError
from app.integrations.messaging.whatsapp_cloud import WhatsAppCloudProvider


async def run(args: argparse.Namespace) -> int:
    s = get_settings()
    if s.whatsapp_access_token is None:
        print("WHATSAPP_ACCESS_TOKEN is not set", file=sys.stderr)
        return 2
    provider = WhatsAppCloudProvider(
        access_token=s.whatsapp_access_token.get_secret_value(),
        api_version=s.whatsapp_api_version,
        api_base=s.whatsapp_api_base,
        timeout=s.whatsapp_request_timeout_seconds,
    )
    try:
        if args.template:
            result = await provider.send_template(
                sender_id=args.phone_number_id,
                to=args.to,
                name=args.template,
                language=args.language,
                body_params=args.param,
            )
        else:
            result = await provider.send_text(
                sender_id=args.phone_number_id, to=args.to, body=args.text
            )
    except MessagingError as exc:
        print(f"FAILED  kind={exc.kind} code={exc.code} retryable={exc.retryable}\n        {exc}")
        return 1
    print(f"ACCEPTED by WhatsApp. message id: {result.provider_message_id}")
    print("Delivery status (sent/delivered/read) arrives later at your webhook.")
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument(
        "--phone-number-id", required=True, help="Meta 'Phone number ID' (not the phone number)"
    )
    p.add_argument("--to", required=True, help="recipient in E.164, e.g. +919876543210")
    p.add_argument("--text", default="Test message from MissedCall AI")
    p.add_argument("--template", default=None)
    p.add_argument("--language", default="en_US")
    p.add_argument(
        "--param", action="append", default=[], help="positional body parameter (repeatable)"
    )
    return asyncio.run(run(p.parse_args()))


if __name__ == "__main__":
    raise SystemExit(main())
