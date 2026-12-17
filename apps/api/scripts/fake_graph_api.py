"""A local stand-in for Meta's Graph API, so the whole WhatsApp pipeline runs with no Meta account.

    python -m scripts.fake_graph_api --port 8020 --webhook-url http://localhost:8010/api/webhooks/whatsapp

Point the API at it (apps/api/.env):

    MESSAGING_PROVIDER=whatsapp_cloud
    WHATSAPP_API_BASE=http://localhost:8020
    WHATSAPP_ACCESS_TOKEN=fake-local-token
    WHATSAPP_APP_SECRET=local-app-secret
    WHATSAPP_VERIFY_TOKEN=local-verify-token

It accepts POST /{version}/{phone_number_id}/messages (Bearer token required), validates the body
against the fields Meta documents, answers with a message id, and (if --webhook-url is given) sends
signed `sent` / `delivered` / `read` status webhooks back to the API a moment later, like Meta does.

For exercising retry handling:  --fail-rate 0.3  makes 30% of sends answer HTTP 429 with error
code 130429 (and a Retry-After header), so you can watch the backoff.
"""

import argparse
import asyncio
import json
import logging
import random
import time
import uuid
from typing import Any

import httpx
import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.core.config import get_settings
from app.integrations.messaging.whatsapp_cloud import SIGNATURE_HEADER, sign

logger = logging.getLogger("fake_graph")


def build_app(
    *, webhook_url: str | None, app_secret: str | None, fail_rate: float, expected_token: str | None
) -> FastAPI:
    app = FastAPI(title="Fake Graph API (local development only)")
    sent: list[dict[str, Any]] = []

    async def push_statuses(message_id: str, phone_number_id: str, recipient: str) -> None:
        if not webhook_url or not app_secret:
            return
        for status, delay in (("sent", 0.3), ("delivered", 1.0), ("read", 2.0)):
            await asyncio.sleep(delay)
            payload = {
                "object": "whatsapp_business_account",
                "entry": [
                    {
                        "id": "0",
                        "changes": [
                            {
                                "field": "messages",
                                "value": {
                                    "messaging_product": "whatsapp",
                                    "metadata": {
                                        "display_phone_number": "0",
                                        "phone_number_id": phone_number_id,
                                    },
                                    "statuses": [
                                        {
                                            "id": message_id,
                                            "status": status,
                                            "timestamp": str(int(time.time())),
                                            "recipient_id": recipient.lstrip("+"),
                                        }
                                    ],
                                },
                            }
                        ],
                    }
                ],
            }
            body = json.dumps(payload).encode()
            try:
                async with httpx.AsyncClient(timeout=10) as client:
                    await client.post(
                        webhook_url,
                        content=body,
                        headers={
                            "Content-Type": "application/json",
                            SIGNATURE_HEADER: sign(app_secret, body),
                        },
                    )
            except httpx.HTTPError:
                logger.warning("could not deliver status webhook to %s", webhook_url)

    @app.post("/{version}/{phone_number_id}/messages")
    async def messages(version: str, phone_number_id: str, request: Request) -> JSONResponse:
        auth = request.headers.get("authorization", "")
        if not auth.startswith("Bearer ") or (expected_token and auth[7:] != expected_token):
            return JSONResponse(
                {
                    "error": {
                        "message": "Invalid OAuth access token",
                        "type": "OAuthException",
                        "code": 190,
                    }
                },
                status_code=401,
            )
        body = await request.json()
        problems = [f"missing {k}" for k in ("messaging_product", "to", "type") if not body.get(k)]
        if body.get("messaging_product") != "whatsapp":
            problems.append("messaging_product must be 'whatsapp'")
        kind = body.get("type")
        if kind == "text" and not (body.get("text") or {}).get("body"):
            problems.append("text.body is required")
        if kind == "template" and not (body.get("template") or {}).get("name"):
            problems.append("template.name is required")
        if problems:
            return JSONResponse(
                {
                    "error": {
                        "message": "(#100) Invalid parameter",
                        "type": "OAuthException",
                        "code": 100,
                        "error_data": {
                            "messaging_product": "whatsapp",
                            "details": "; ".join(problems),
                        },
                    }
                },
                status_code=400,
            )
        if random.random() < fail_rate:  # noqa: S311 - a dev fake, not security
            return JSONResponse(
                {
                    "error": {
                        "message": "Throughput limit",
                        "type": "OAuthException",
                        "code": 130429,
                    }
                },
                status_code=429,
                headers={"Retry-After": "3"},
            )

        message_id = f"wamid.FAKE{uuid.uuid4().hex[:20]}"
        sent.append(body)
        print(f"[fake graph] {kind} -> {body['to']} ({message_id})")
        asyncio.create_task(push_statuses(message_id, phone_number_id, body["to"]))
        return JSONResponse(
            {
                "messaging_product": "whatsapp",
                "contacts": [{"input": body["to"], "wa_id": str(body["to"]).lstrip("+")}],
                "messages": [{"id": message_id}],
            }
        )

    @app.get("/_sent")
    async def list_sent() -> list[dict[str, Any]]:
        return sent

    return app


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("--port", type=int, default=8020)
    parser.add_argument("--webhook-url", default=None)
    parser.add_argument("--fail-rate", type=float, default=0.0)
    args = parser.parse_args()
    settings = get_settings()
    secret = (
        settings.whatsapp_app_secret.get_secret_value() if settings.whatsapp_app_secret else None
    )
    token = (
        settings.whatsapp_access_token.get_secret_value()
        if settings.whatsapp_access_token
        else None
    )
    if args.webhook_url and not secret:
        print("WHATSAPP_APP_SECRET is not set: status webhooks cannot be signed", flush=True)
    uvicorn.run(
        build_app(
            webhook_url=args.webhook_url,
            app_secret=secret,
            fail_rate=args.fail_rate,
            expected_token=token,
        ),
        host="127.0.0.1",
        port=args.port,
        log_level="warning",
    )


if __name__ == "__main__":
    main()
