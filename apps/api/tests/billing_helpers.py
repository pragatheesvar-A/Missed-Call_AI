"""Builders for Razorpay webhooks, a fake Razorpay API, and a billing-enabled tenant harness."""

import json
import time
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.db.models import Invoice, Payment, Subscription, UsageCounter, WebhookEvent
from app.integrations.billing.razorpay import sign_webhook

WEBHOOK_SECRET = "rzp-webhook-secret-not-a-real-credential"
KEY_ID = "rzp_test_publicKeyId123"
KEY_SECRET = "rzp-key-secret-not-a-real-credential"
PLAN_IDS = {"starter": "plan_STARTER_test", "growth": "plan_GROWTH_test", "pro": "plan_PRO_test"}
API = "/api/v1"
WEBHOOK = "/api/webhooks/razorpay"
DAY = timedelta(days=1)


def enable_billing(monkeypatch: Any, **overrides: Any) -> None:
    s = get_settings()
    values: dict[str, Any] = {
        "razorpay_key_id": KEY_ID,
        "razorpay_key_secret": SecretStr(KEY_SECRET),
        "razorpay_webhook_secret": SecretStr(WEBHOOK_SECRET),
        "razorpay_plan_id_starter": PLAN_IDS["starter"],
        "razorpay_plan_id_growth": PLAN_IDS["growth"],
        "razorpay_plan_id_pro": PLAN_IDS["pro"],
        "billing_enforced": True,
    }
    values.update(overrides)
    for key, value in values.items():
        monkeypatch.setattr(s, key, value)


# ------------------------------------------------------------------------------ entities


def unix(dt: datetime) -> int:
    return int(dt.timestamp())


def subscription_entity(
    sub_id: str,
    status: str,
    *,
    plan: str = "growth",
    start: datetime | None = None,
    end: datetime | None = None,
    notes: dict[str, Any] | None = None,
    ended_at: datetime | None = None,
    scheduled: bool = False,
) -> dict[str, Any]:
    now = datetime.now(UTC)
    start = start or now
    end = end or now + 30 * DAY
    return {
        "id": sub_id,
        "entity": "subscription",
        "plan_id": PLAN_IDS[plan],
        "status": status,
        "current_start": unix(start),
        "current_end": unix(end),
        "ended_at": unix(ended_at) if ended_at else None,
        "notes": notes or {},
        "has_scheduled_changes": scheduled,
        "paid_count": 1,
    }


def payment_entity(
    payment_id: str,
    *,
    amount: int = 599_900,
    status: str = "captured",
    invoice_id: str | None = None,
    error_code: str | None = None,
    error_description: str | None = None,
    notes: dict[str, Any] | None = None,
    method: str = "card",
) -> dict[str, Any]:
    entity: dict[str, Any] = {
        "id": payment_id,
        "entity": "payment",
        "amount": amount,
        "currency": "INR",
        "status": status,
        "method": method,
        "invoice_id": invoice_id,
        "email": "customer@example.com",  # personal data that must never be stored from the ledger
        "contact": "+919876543210",
        "notes": notes or {},
        "created_at": int(time.time()),
    }
    if error_code:
        entity["error_code"] = error_code
        entity["error_description"] = error_description
    return entity


def invoice_entity(
    invoice_id: str,
    *,
    payment_id: str | None = None,
    sub_id: str | None = None,
    amount: int = 599_900,
    number: str = "INV-0001",
) -> dict[str, Any]:
    now = datetime.now(UTC)
    entity: dict[str, Any] = {
        "id": invoice_id,
        "entity": "invoice",
        "invoice_number": number,
        "status": "paid",
        "amount": amount,
        "tax_amount": 38_115,
        "currency": "INR",
        "payment_id": payment_id,
        "short_url": f"https://rzp.io/i/{invoice_id}",
        "billing_start": unix(now),
        "billing_end": unix(now + 30 * DAY),
        "issued_at": unix(now),
    }
    if sub_id:
        entity["subscription_id"] = sub_id
    return entity


def event_body(
    name: str,
    *,
    sub: dict | None = None,
    payment: dict | None = None,
    invoice: dict | None = None,
    created_at: int | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {}
    for key, entity in (("subscription", sub), ("payment", payment), ("invoice", invoice)):
        if entity is not None:
            payload[key] = {"entity": entity}
    return {
        "entity": "event",
        "account_id": "acc_test",
        "event": name,
        "contains": list(payload),
        "payload": payload,
        "created_at": created_at or int(time.time()),
    }


async def post_event(
    client: httpx.AsyncClient,
    body: dict[str, Any] | None,
    *,
    event_id: str | None = None,
    secret: str | None = WEBHOOK_SECRET,
    signature: str | None = None,
    raw: bytes | None = None,
    with_event_id: bool = True,
) -> httpx.Response:
    data = raw if raw is not None else json.dumps(body).encode()
    headers = {"Content-Type": "application/json"}
    if with_event_id:
        headers["x-razorpay-event-id"] = event_id or f"evt_{uuid.uuid4().hex[:16]}"
    if signature is not None:
        headers["X-Razorpay-Signature"] = signature
    elif secret is not None:
        headers["X-Razorpay-Signature"] = sign_webhook(secret, data)
    return await client.post(WEBHOOK, content=data, headers=headers)


# ------------------------------------------------------------------------- fake Razorpay API


@dataclass
class FakeRazorpay:
    """A stand-in for api.razorpay.com that records every call and can be told to refuse."""

    requests: list[dict[str, Any]] = field(default_factory=list)
    refuse: dict[str, tuple[int, dict[str, Any]]] = field(
        default_factory=dict
    )  # "PATCH" / "POST /cancel" -> reply
    counter: int = 0

    def handler(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        path = request.url.path
        self.requests.append(
            {
                "method": request.method,
                "path": path,
                "body": body,
                "auth": request.headers.get("authorization"),
            }
        )
        key = f"{request.method} cancel" if path.endswith("/cancel") else request.method
        if key in self.refuse:
            status, payload = self.refuse[key]
            return httpx.Response(status, json=payload)
        if request.method == "POST" and path == "/v1/subscriptions":
            self.counter += 1
            return httpx.Response(
                200,
                json={
                    "id": f"sub_TEST{self.counter:04d}",
                    "entity": "subscription",
                    "status": "created",
                    "short_url": f"https://rzp.io/rzp/TEST{self.counter}",
                    "plan_id": body["plan_id"],
                },
            )
        if request.method == "PATCH":
            return httpx.Response(
                200,
                json={
                    "id": path.rsplit("/", 1)[-1],
                    "has_scheduled_changes": body.get("schedule_change_at") == "cycle_end",
                },
            )
        if path.endswith("/cancel"):
            return httpx.Response(200, json={"id": path.split("/")[-2], "status": "cancelled"})
        return httpx.Response(
            404, json={"error": {"code": "BAD_REQUEST_ERROR", "description": "not found"}}
        )

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(self.handler))

    def calls(self, method: str) -> list[dict[str, Any]]:
        return [r for r in self.requests if r["method"] == method]


UPI_REFUSAL = (
    400,
    {
        "error": {
            "code": "BAD_REQUEST_ERROR",
            "description": "Subscriptions cannot be updated when payment mode is UPI",
        }
    },
)


# --------------------------------------------------------------------------------- harness


@dataclass
class Bill:
    owner: Any
    business_id: uuid.UUID
    engine: AsyncEngine
    fake: FakeRazorpay
    client: httpx.AsyncClient
    clock: int = field(default_factory=lambda: int(time.time()))

    @property
    def maker(self) -> async_sessionmaker[AsyncSession]:
        return async_sessionmaker(self.engine, expire_on_commit=False)

    @property
    def headers(self) -> dict[str, str]:
        return dict(self.owner.headers)

    async def sub(self) -> Subscription:
        async with self.maker() as s:
            row = await s.scalar(
                select(Subscription)
                .where(Subscription.business_id == self.business_id)
                .execution_options(populate_existing=True)
            )
            assert row is not None
            return row

    async def set_sub(self, **values: Any) -> None:
        """TEST SETUP ONLY: put a subscription into a state (time travel, existing subscription).
        The product itself has no code path that does this outside a verified webhook."""
        async with self.maker() as s:
            row = await s.scalar(
                select(Subscription).where(Subscription.business_id == self.business_id)
            )
            assert row is not None
            for k, v in values.items():
                setattr(row, k, v)
            await s.commit()

    async def payments(self) -> list[Payment]:
        async with self.maker() as s:
            return list(
                (
                    await s.scalars(
                        select(Payment)
                        .where(Payment.business_id == self.business_id)
                        .order_by(Payment.occurred_at, Payment.provider_payment_id)
                        .execution_options(populate_existing=True)
                    )
                ).all()
            )

    async def invoices(self) -> list[Invoice]:
        async with self.maker() as s:
            return list(
                (
                    await s.scalars(
                        select(Invoice)
                        .where(Invoice.business_id == self.business_id)
                        .execution_options(populate_existing=True)
                    )
                ).all()
            )

    async def ledger(self) -> list[WebhookEvent]:
        async with self.maker() as s:
            return list(
                (
                    await s.scalars(
                        select(WebhookEvent)
                        .where(WebhookEvent.provider == "razorpay")
                        .order_by(WebhookEvent.received_at)
                        .execution_options(populate_existing=True)
                    )
                ).all()
            )

    async def usage(self, metric: str) -> int:
        async with self.maker() as s:
            rows = await s.scalars(
                select(UsageCounter).where(
                    UsageCounter.business_id == self.business_id, UsageCounter.metric == metric
                )
            )
            return sum(r.count for r in rows)

    def tick(self) -> int:
        self.clock += 1
        return self.clock

    async def subscribe(self, plan: str = "growth") -> str:
        resp = await self.client.post(
            f"{API}/billing/subscribe", json={"plan": plan}, headers=self.headers
        )
        assert resp.status_code == 200, resp.text
        return str(resp.json()["provider_subscription_id"])

    async def send(
        self,
        name: str,
        sub_id: str,
        status: str,
        *,
        plan: str = "growth",
        payment: dict | None = None,
        invoice: dict | None = None,
        created_at: int | None = None,
        event_id: str | None = None,
        scheduled: bool = False,
        start: datetime | None = None,
        end: datetime | None = None,
        ended_at: datetime | None = None,
    ) -> httpx.Response:
        sub = await self.sub()
        entity = subscription_entity(
            sub_id,
            status,
            plan=plan,
            start=start,
            end=end,
            ended_at=ended_at,
            scheduled=scheduled,
            notes={"business_id": str(self.business_id), "local_subscription_id": str(sub.id)},
        )
        return await post_event(
            self.client,
            event_body(
                name,
                sub=entity,
                payment=payment,
                invoice=invoice,
                created_at=created_at or self.tick(),
            ),
            event_id=event_id,
        )

    async def go_live(self, plan: str = "growth", *, trial_over: bool = True) -> str:
        """Subscribe and let the verified webhooks say the payment happened (authenticated,
        activated, charged): the only way a subscription becomes active."""
        if trial_over:
            await self.set_sub(trial_ends_at=datetime.now(UTC) - DAY, status="expired")
        sub_id = await self.subscribe(plan)
        await self.send("subscription.authenticated", sub_id, "authenticated", plan=plan)
        await self.send("subscription.activated", sub_id, "active", plan=plan)
        pay = payment_entity(f"pay_{uuid.uuid4().hex[:10]}", amount=599_900)
        await self.send("subscription.charged", sub_id, "active", plan=plan, payment=pay)
        return sub_id
