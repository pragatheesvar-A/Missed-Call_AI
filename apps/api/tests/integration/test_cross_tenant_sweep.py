"""Every endpoint, not a hand-picked few: Business A must never read or change Business B's records.

The route list comes from the app's own OpenAPI schema, so an endpoint added later is covered automatically.
"""

import re
import uuid
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select

from app.core.config import get_settings
from app.db.models import (
    Appointment,
    BusinessPhoneNumber,
    Call,
    Conversation,
    Lead,
    Message,
    Notification,
)
from tests.factories import make_lead

API = "/api/v1"
B_PHONE = "+15550188877"
PARAM = re.compile(r"\{[^}]+\}")
# Not tenant data: provider callbacks authenticate by signature/token, public pages have no tenant.
SKIP_PREFIXES = ("/api/webhooks", "/api/public", "/health", "/api/v1/dev")


@pytest.fixture
def no_rate_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    """The sweep sends hundreds of requests in a second; the limiter (tested on its own elsewhere) would answer
    most of them 429 and hide what this test is looking for. Must be requested before `app`."""
    monkeypatch.setenv("RATE_LIMIT_ENABLED", "false")
    get_settings.cache_clear()


async def _business_b_records(db, business_id: str) -> dict[str, str]:  # type: ignore[no-untyped-def]
    bid = uuid.UUID(business_id)
    lead = await make_lead(
        db, bid, phone=B_PHONE, messages=(("customer", "B-secret-issue"), ("ai", "Reply to B"))
    )
    conversation = await db.scalar(select(Conversation).where(Conversation.lead_id == lead.id))
    message = await db.scalar(select(Message).where(Message.conversation_id == conversation.id))
    call = Call(
        business_id=bid,
        provider="simulated",
        provider_call_id=f"b-{uuid.uuid4().hex}",
        from_phone=B_PHONE,
        is_missed=True,
        status="no_answer",
        lead_id=lead.id,
    )
    start = datetime.now(UTC) + timedelta(days=2)
    appointment = Appointment(
        business_id=bid,
        lead_id=lead.id,
        customer_id=lead.customer_id,
        starts_at=start,
        ends_at=start + timedelta(hours=1),
        status="confirmed",
        service_type="B-only service",
    )
    notification = Notification(business_id=bid, type="lead.created", title="New lead for B")
    number = BusinessPhoneNumber(business_id=bid, phone="+15550199911", provider="exotel")
    db.add_all([call, appointment, notification, number])
    await db.commit()
    return {
        "lead": str(lead.id),
        "customer": str(lead.customer_id),
        "conversation": str(conversation.id),
        "message": str(message.id),
        "call": str(call.id),
        "appointment": str(appointment.id),
        "notification": str(notification.id),
        "phone_number": str(number.id),
    }


ROWS = {
    "lead": Lead,
    "conversation": Conversation,
    "message": Message,
    "call": Call,
    "appointment": Appointment,
    "notification": Notification,
    "phone_number": BusinessPhoneNumber,
}


def _routes(app: FastAPI) -> list[tuple[str, str]]:
    out = []
    for path, ops in app.openapi()["paths"].items():
        if path.startswith(SKIP_PREFIXES):
            continue
        out += [
            (method.upper(), path)
            for method in ops
            if method in ("get", "post", "put", "patch", "delete")
        ]
    return out


def _leaks(body: str, ids: dict[str, str]) -> list[str]:
    found = [name for name, value in ids.items() if value in body]
    return (
        found
        + (["phone"] if B_PHONE in body or B_PHONE.lstrip("+") in body else [])
        + (["message text"] if "B-secret-issue" in body else [])
    )


async def test_no_endpoint_shows_business_b_data_to_business_a(
    no_rate_limit, client: httpx.AsyncClient, app: FastAPI, make_user, onboard, db, fake_llm
) -> None:  # type: ignore[no-untyped-def]
    # fake_llm: with AI configured, AI endpoints reach their ownership check instead of stopping at
    # "AI not configured" (which answers identically for every id, so it could hide nothing either way).
    a, b = await make_user("sweep-a"), await make_user("sweep-b")
    await onboard(a, "Sweep A")
    biz_b = await onboard(b, "Sweep B")
    ids = await _business_b_records(db, biz_b["id"])

    problems: list[str] = []
    checked = 0
    for method, path in _routes(app):
        targets = (
            [path] if not PARAM.search(path) else [PARAM.sub(value, path) for value in ids.values()]
        )
        for url in targets:
            if method == "GET":
                resp = await client.get(url, headers=a.headers)
            elif not PARAM.search(path):
                continue  # writes without an id act on A's own business: not a cross-tenant path
            else:
                resp = await client.request(method, url, json={}, headers=a.headers)
            checked += 1
            if resp.status_code >= 500:
                problems.append(f"{method} {url}: server error {resp.status_code}")
            elif (
                method != "GET"
                and resp.status_code < 300
                and not (method == "DELETE" and resp.status_code == 204)
            ):
                # An idempotent DELETE answers 204 whether or not a row of the caller's matched;
                # the survival check below proves B's rows were not the ones removed.
                problems.append(f"{method} {url}: A changed B's record ({resp.status_code})")
            elif leaked := _leaks(resp.text, ids):
                problems.append(f"{method} {url}: leaked {leaked} ({resp.status_code})")
    assert checked > 50, f"only {checked} requests: route discovery is broken"
    assert not problems, "\n".join(problems)

    # ...and B's records are exactly as B left them.
    lead = await client.get(f"{API}/leads/{ids['lead']}", headers=b.headers)
    assert lead.status_code == 200 and lead.json()["status"] == "new"
    await db.rollback()
    missing = [
        name for name, model in ROWS.items() if await db.get(model, uuid.UUID(ids[name])) is None
    ]
    assert not missing, f"B's records were deleted by A: {missing}"
    appointment = await db.get(Appointment, uuid.UUID(ids["appointment"]))
    assert appointment is not None and appointment.status == "confirmed"
