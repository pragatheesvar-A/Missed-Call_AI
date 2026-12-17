"""A local stand-in for Razorpay so the billing flow runs with no Razorpay account.

    python -m scripts.fake_razorpay_api --port 8030 --webhook-url http://localhost:8010/api/webhooks/razorpay

Point the API at it (apps/api/.env):
    RAZORPAY_API_BASE=http://localhost:8030   RAZORPAY_KEY_ID=rzp_test_local   RAZORPAY_KEY_SECRET=local-secret
    RAZORPAY_WEBHOOK_SECRET=local-webhook-secret
    RAZORPAY_PLAN_ID_STARTER=plan_local_starter  RAZORPAY_PLAN_ID_GROWTH=plan_local_growth  RAZORPAY_PLAN_ID_PRO=plan_local_pro

It implements create/update/cancel subscription. Nothing is paid until you say so:
    POST /_pay/{subscription_id}        sends the signed webhooks Razorpay would (authenticated, activated,
                                        charged, invoice.paid)
    POST /_fail/{subscription_id}       sends subscription.pending (a failed renewal)
    POST /_cancel_now/{subscription_id} sends subscription.cancelled
The signature is computed as Razorpay documents (HMAC-SHA256 of the raw body with the webhook secret),
so the real verification code is exercised. Amounts come from app/billing/plans.py.
"""

import argparse
import asyncio
import json
import time
import uuid
from typing import Any

import httpx
import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.billing.plans import PLANS
from app.core.config import get_settings
from app.integrations.billing.razorpay import SIGNATURE_HEADER, sign_webhook

DEMO_AMOUNTS = {
    plan.code.value: plan.price_paise for plan in PLANS.values()
}  # from the central config


def build_app(
    *, webhook_url: str | None, webhook_secret: str | None, plan_ids: dict[str, str]
) -> FastAPI:
    app = FastAPI(title="Fake Razorpay (local development only)")
    subs: dict[str, dict[str, Any]] = {}
    plan_by_id = {v: k for k, v in plan_ids.items()}
    pending: set[asyncio.Task[Any]] = set()

    def defer(coro: Any) -> None:
        """Razorpay delivers webhooks after it has answered the API call, never inside it."""
        task = asyncio.create_task(coro)
        pending.add(task)
        task.add_done_callback(pending.discard)

    async def send(
        name: str,
        sub: dict[str, Any],
        payment: dict[str, Any] | None = None,
        invoice: dict[str, Any] | None = None,
    ) -> int:
        if not webhook_url or not webhook_secret:
            return 0
        payload: dict[str, Any] = {"subscription": {"entity": sub}}
        if payment:
            payload["payment"] = {"entity": payment}
        if invoice:
            payload["invoice"] = {"entity": invoice}
        body = json.dumps(
            {
                "entity": "event",
                "event": name,
                "contains": list(payload),
                "payload": payload,
                "created_at": int(time.time()),
            }
        ).encode()
        headers = {
            "Content-Type": "application/json",
            SIGNATURE_HEADER: sign_webhook(webhook_secret, body),
            "x-razorpay-event-id": f"evt_{uuid.uuid4().hex[:14]}",
        }
        async with httpx.AsyncClient(timeout=10) as client:
            response = await client.post(webhook_url, content=body, headers=headers)
        return response.status_code

    @app.post("/v1/plans")
    async def create_plan(request: Request) -> dict[str, Any]:
        body = await request.json()
        return {"id": f"plan_{uuid.uuid4().hex[:10]}", "entity": "plan", "item": body.get("item")}

    @app.post("/v1/subscriptions")
    async def create(request: Request) -> Any:
        body = await request.json()
        if not body.get("plan_id") or not isinstance(body.get("total_count"), int):
            error = {
                "code": "BAD_REQUEST_ERROR",
                "description": "plan_id and total_count are required",
            }
            return JSONResponse({"error": error}, status_code=400)
        sid = f"sub_{uuid.uuid4().hex[:12]}"
        subs[sid] = {
            "id": sid,
            "entity": "subscription",
            "plan_id": body["plan_id"],
            "status": "created",
            "notes": body.get("notes", {}),
            "paid_count": 0,
            "has_scheduled_changes": False,
            "current_start": None,
            "current_end": None,
            "ended_at": None,
        }
        return {**subs[sid], "short_url": f"https://rzp.io/rzp/{sid}"}

    @app.patch("/v1/subscriptions/{sid}")
    async def update(sid: str, request: Request) -> Any:
        body = await request.json()
        sub = subs.get(sid)
        if sub is None or sub["status"] not in ("authenticated", "active"):
            error = {"code": "BAD_REQUEST_ERROR", "description": "cannot update in this state"}
            return JSONResponse({"error": error}, status_code=400)
        if body.get("schedule_change_at") == "now":
            sub["plan_id"] = body["plan_id"]
            defer(send("subscription.updated", dict(sub)))  # like Razorpay: after replying
        else:
            sub["has_scheduled_changes"] = True
        return {"id": sid, "has_scheduled_changes": sub["has_scheduled_changes"]}

    @app.post("/v1/subscriptions/{sid}/cancel")
    async def cancel(sid: str, request: Request) -> Any:
        body = await request.json()
        sub = subs.get(sid)
        if sub is None or sub["status"] not in ("authenticated", "active"):
            error = {"code": "BAD_REQUEST_ERROR", "description": "cannot cancel in this state"}
            return JSONResponse({"error": error}, status_code=400)
        if not body.get("cancel_at_cycle_end"):
            sub["status"], sub["ended_at"] = "cancelled", int(time.time())
            defer(send("subscription.cancelled", dict(sub)))
        return {"id": sid, "status": sub["status"]}

    @app.post("/_pay/{sid}")
    async def pay(sid: str) -> dict[str, Any]:
        sub = subs[sid]
        now = int(time.time())
        sub["status"] = "authenticated"
        codes = [await send("subscription.authenticated", sub)]
        sub.update(
            status="active",
            current_start=now,
            current_end=now + 30 * 86_400,
            paid_count=sub["paid_count"] + 1,
        )
        codes.append(await send("subscription.activated", sub))
        amount = DEMO_AMOUNTS.get(plan_by_id.get(sub["plan_id"], ""), 100)
        payment = {
            "id": f"pay_{uuid.uuid4().hex[:12]}",
            "entity": "payment",
            "amount": amount,
            "currency": "INR",
            "status": "captured",
            "method": "card",
            "invoice_id": f"inv_{uuid.uuid4().hex[:10]}",
            "created_at": now,
        }
        codes.append(await send("subscription.charged", sub, payment=payment))
        invoice = {
            "id": payment["invoice_id"],
            "entity": "invoice",
            "status": "paid",
            "amount": amount,
            "currency": "INR",
            "payment_id": payment["id"],
            "subscription_id": sid,
            "invoice_number": f"LOCAL-{uuid.uuid4().hex[:6].upper()}",
            "short_url": f"https://rzp.io/i/{payment['invoice_id']}",
            "billing_start": now,
            "billing_end": now + 30 * 86_400,
            "issued_at": now,
        }
        codes.append(await send("invoice.paid", sub, invoice=invoice))
        return {"webhook_status_codes": codes}

    @app.post("/_fail/{sid}")
    async def fail(sid: str) -> dict[str, Any]:
        subs[sid]["status"] = "pending"
        return {"webhook_status_code": await send("subscription.pending", subs[sid])}

    @app.post("/_cancel_now/{sid}")
    async def cancel_now(sid: str) -> dict[str, Any]:
        subs[sid].update(status="cancelled", ended_at=int(time.time()))
        return {"webhook_status_code": await send("subscription.cancelled", subs[sid])}

    return app


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("--port", type=int, default=8030)
    parser.add_argument("--webhook-url", default=None)
    args = parser.parse_args()
    s = get_settings()
    secret = s.razorpay_webhook_secret.get_secret_value() if s.razorpay_webhook_secret else None
    ids = {
        "starter": s.razorpay_plan_id_starter or "",
        "growth": s.razorpay_plan_id_growth or "",
        "pro": s.razorpay_plan_id_pro or "",
    }
    app = build_app(webhook_url=args.webhook_url, webhook_secret=secret, plan_ids=ids)
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
