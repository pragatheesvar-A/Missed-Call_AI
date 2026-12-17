import asyncio
import json
import time
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from sqlalchemy import func, select, text

from app.db.models import Customer, Lead, WebhookEvent
from app.integrations.telephony.simulated import SIGNATURE_HEADER, TIMESTAMP_HEADER, sign
from tests.conftest import WEBHOOK_SECRET
from tests.factories import make_lead

URL = "/api/webhooks/missed-call"


def payload(business: str, /, **overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "call_id": f"call_{uuid.uuid4().hex[:12]}",
        "business_id": business,
        "caller_phone": "+15550100123",
        "call_status": "missed",
        "timestamp": datetime.now(UTC).isoformat(),
        "duration": 0,
    }
    body.update(overrides)
    return body


def signed(
    body: Any,
    *,
    secret: str = WEBHOOK_SECRET,
    timestamp: int | None = None,
    raw: bytes | None = None,
) -> dict[str, Any]:
    """kwargs for client.post(): signed raw bytes + headers."""
    data = raw if raw is not None else json.dumps(body).encode()
    ts = timestamp if timestamp is not None else int(time.time())
    return {
        "content": data,
        "headers": {
            "Content-Type": "application/json",
            TIMESTAMP_HEADER: str(ts),
            SIGNATURE_HEADER: sign(secret, ts, data),
        },
    }


async def counts(db) -> tuple[int, int, int]:  # type: ignore[no-untyped-def]
    n = lambda model: db.scalar(select(func.count()).select_from(model))  # noqa: E731
    return await n(Customer), await n(Lead), await n(WebhookEvent)


@pytest.fixture
async def biz(make_user, onboard):  # type: ignore[no-untyped-def]
    owner = await make_user("owner")
    return owner, await onboard(owner)


# ------------------------------------------------------------------ happy path


async def test_missed_call_creates_customer_and_lead(client: httpx.AsyncClient, biz, db) -> None:  # type: ignore[no-untyped-def]
    owner, business = biz
    body = payload(business["id"], call_id="call_abc123", duration=14)
    resp = await client.post(URL, **signed(body))

    assert resp.status_code == 200, resp.text
    result = resp.json()
    assert result["status"] == "processed"
    assert result["call_id"] == "call_abc123"
    assert result["lead_created"] is True

    lead = await db.get(Lead, uuid.UUID(result["lead_id"]))
    assert lead is not None
    assert str(lead.business_id) == business["id"]
    assert lead.source == "missed_call"
    assert lead.status == "contacted"  # Phase 3: the opening message went out
    assert lead.first_response_at is not None
    assert lead.source_call_id == "call_abc123"
    assert lead.missed_call_at is not None
    assert lead.created_at is not None
    customer = await db.get(Customer, lead.customer_id)
    assert customer.phone == "+15550100123"

    event = await db.scalar(select(WebhookEvent))
    assert (event.provider, event.event_type, event.external_id) == (
        "simulated",
        "missed_call",
        "call_abc123",
    )
    assert event.status == "processed" and event.lead_id == lead.id and event.processed_at


async def test_lead_appears_in_the_dashboard_api(client: httpx.AsyncClient, biz) -> None:  # type: ignore[no-untyped-def]
    owner, business = biz
    result = (await client.post(URL, **signed(payload(business["id"])))).json()

    leads = (await client.get("/api/v1/leads", headers=owner.headers)).json()
    assert leads["total"] == 1
    item = leads["items"][0]
    assert item["id"] == result["lead_id"]
    assert item["source"] == "missed_call" and item["status"] == "contacted"
    assert item["conversation_id"] == result["conversation_id"]
    assert item["customer"]["phone"] == "+15550100123"
    assert item["source_call_id"] == result["call_id"]

    summary = (await client.get("/api/v1/dashboard/summary", headers=owner.headers)).json()
    assert summary["total_leads"] == 1 and summary["new_leads_7d"] == 1
    assert summary["recent_leads"][0]["id"] == result["lead_id"]


async def test_extra_provider_fields_are_ignored(client: httpx.AsyncClient, biz) -> None:  # type: ignore[no-untyped-def]
    _, business = biz
    body = payload(business["id"], carrier="acme", ring_seconds=22)
    assert (await client.post(URL, **signed(body))).status_code == 200


# ------------------------------------------------------------------ idempotency


async def test_duplicate_call_id_is_processed_once(client: httpx.AsyncClient, biz, db) -> None:  # type: ignore[no-untyped-def]
    _, business = biz
    body = payload(business["id"], call_id="call_dup")
    first = (await client.post(URL, **signed(body))).json()
    second_resp = await client.post(URL, **signed(body))
    second = second_resp.json()

    assert second_resp.status_code == 200  # provider retries must get a 2xx
    assert first["status"] == "processed" and first["lead_created"] is True
    assert second["status"] == "duplicate" and second["lead_created"] is False
    assert second["lead_id"] == first["lead_id"]
    assert await counts(db) == (1, 1, 1)


async def test_concurrent_deliveries_of_one_call_create_one_lead(
    client: httpx.AsyncClient, biz, db
) -> None:  # type: ignore[no-untyped-def]
    _, business = biz
    body = payload(business["id"], call_id="call_race")
    responses = await asyncio.gather(*(client.post(URL, **signed(body)) for _ in range(6)))

    assert all(r.status_code == 200 for r in responses)
    statuses = sorted(r.json()["status"] for r in responses)
    assert statuses == ["duplicate"] * 5 + ["processed"]
    assert len({r.json()["lead_id"] for r in responses}) == 1
    assert await counts(db) == (1, 1, 1)


async def test_concurrent_calls_from_one_number_share_a_lead(
    client: httpx.AsyncClient, biz, db
) -> None:  # type: ignore[no-untyped-def]
    _, business = biz
    bodies = [payload(business["id"], call_id=f"call_multi_{i}") for i in range(5)]
    responses = await asyncio.gather(*(client.post(URL, **signed(b)) for b in bodies))

    assert all(r.status_code == 200 for r in responses)
    assert sum(r.json()["lead_created"] for r in responses) == 1
    assert len({r.json()["lead_id"] for r in responses}) == 1
    assert await counts(db) == (1, 1, 5)  # 1 customer, 1 lead, 5 distinct calls recorded


async def test_repeat_call_reuses_open_lead_and_advances_missed_call_at(  # type: ignore[no-untyped-def]
    client: httpx.AsyncClient, biz, db
) -> None:
    _, business = biz
    earlier = datetime.now(UTC) - timedelta(hours=2)
    first = (
        await client.post(URL, **signed(payload(business["id"], timestamp=earlier.isoformat())))
    ).json()
    second = (await client.post(URL, **signed(payload(business["id"])))).json()

    assert second["status"] == "processed" and second["lead_created"] is False
    assert second["lead_id"] == first["lead_id"]
    lead = await db.get(Lead, uuid.UUID(first["lead_id"]))
    await db.refresh(lead)
    assert lead.missed_call_at > earlier + timedelta(hours=1)
    # an older, out-of-order event must not move it backwards
    stale = datetime.now(UTC) - timedelta(days=1)
    await client.post(URL, **signed(payload(business["id"], timestamp=stale.isoformat())))
    await db.refresh(lead)
    assert lead.missed_call_at > earlier + timedelta(hours=1)


async def test_new_lead_created_when_previous_one_is_closed(
    client: httpx.AsyncClient, biz, db
) -> None:  # type: ignore[no-untyped-def]
    _, business = biz
    old = await make_lead(
        db, business["id"], phone="+15550100123", status="lost", with_conversation=False
    )
    result = (await client.post(URL, **signed(payload(business["id"])))).json()
    assert result["lead_created"] is True and result["lead_id"] != str(old.id)
    assert await db.scalar(select(func.count()).select_from(Customer)) == 1  # same customer reused


async def test_same_number_at_two_businesses_gets_two_customers(
    client: httpx.AsyncClient, make_user, onboard, db
) -> None:  # type: ignore[no-untyped-def]
    a, b = await make_user("a"), await make_user("b")
    biz_a, biz_b = await onboard(a, "A"), await onboard(b, "B")
    ra = (await client.post(URL, **signed(payload(biz_a["id"])))).json()
    rb = (await client.post(URL, **signed(payload(biz_b["id"])))).json()
    assert ra["lead_id"] != rb["lead_id"]
    assert await db.scalar(select(func.count()).select_from(Customer)) == 2
    # tenant isolation still holds in the dashboard
    assert (await client.get("/api/v1/leads", headers=a.headers)).json()["total"] == 1


async def test_call_id_reused_for_another_business_is_a_conflict(
    client: httpx.AsyncClient, make_user, onboard, db
) -> None:  # type: ignore[no-untyped-def]
    a, b = await make_user("a"), await make_user("b")
    biz_a, biz_b = await onboard(a, "A"), await onboard(b, "B")
    await client.post(URL, **signed(payload(biz_a["id"], call_id="call_x")))
    resp = await client.post(URL, **signed(payload(biz_b["id"], call_id="call_x")))
    assert resp.status_code == 409
    assert resp.json()["error"]["code"] == "call_id_conflict"
    assert str(biz_a["id"]) not in resp.text  # never leaks the other tenant
    assert (await client.get("/api/v1/leads", headers=b.headers)).json()["total"] == 0


# ------------------------------------------------------------ non-missed calls


@pytest.mark.parametrize("status", ["answered", "completed"])
async def test_answered_calls_are_acknowledged_but_create_no_lead(
    client: httpx.AsyncClient, biz, db, status: str
) -> None:  # type: ignore[no-untyped-def]
    _, business = biz
    body = payload(business["id"], call_status=status, duration=95)
    resp = await client.post(URL, **signed(body))
    assert resp.status_code == 200
    assert resp.json() == {
        "status": "ignored",
        "call_id": body["call_id"],
        "lead_id": None,
        "lead_created": False,
        "conversation_id": None,  # an answered call starts no conversation
    }
    assert await counts(db) == (0, 0, 1)
    again = await client.post(URL, **signed(body))
    assert again.json()["status"] == "duplicate"


@pytest.mark.parametrize("status", ["missed", "no_answer", "busy", "rejected"])
async def test_all_missed_statuses_create_leads(
    client: httpx.AsyncClient, biz, status: str
) -> None:  # type: ignore[no-untyped-def]
    _, business = biz
    resp = await client.post(URL, **signed(payload(business["id"], call_status=status)))
    assert resp.json()["lead_created"] is True


# ---------------------------------------------------------- rejection / safety


async def test_missing_or_invalid_signature_is_401_and_stores_nothing(
    client: httpx.AsyncClient, biz, db
) -> None:  # type: ignore[no-untyped-def]
    _, business = biz
    body = json.dumps(payload(business["id"])).encode()
    ts = int(time.time())
    good_sig = sign(WEBHOOK_SECRET, ts, body)
    cases: dict[str, dict[str, str]] = {
        "no headers": {},
        "no signature": {TIMESTAMP_HEADER: str(ts)},
        "no timestamp": {SIGNATURE_HEADER: good_sig},
        "wrong secret": {
            TIMESTAMP_HEADER: str(ts),
            SIGNATURE_HEADER: sign("other-secret", ts, body),
        },
        "garbage": {TIMESTAMP_HEADER: str(ts), SIGNATURE_HEADER: "v1=deadbeef"},
        "bad scheme": {TIMESTAMP_HEADER: str(ts), SIGNATURE_HEADER: good_sig.replace("v1=", "v2=")},
        "non-numeric ts": {TIMESTAMP_HEADER: "yesterday", SIGNATURE_HEADER: good_sig},
        "ts not covered by sig": {TIMESTAMP_HEADER: str(ts + 1), SIGNATURE_HEADER: good_sig},
    }
    for name, headers in cases.items():
        resp = await client.post(
            URL, content=body, headers={"Content-Type": "application/json", **headers}
        )
        assert resp.status_code == 401, name
        assert resp.json()["error"]["code"] == "invalid_signature", name
    assert await counts(db) == (0, 0, 0)


async def test_tampered_body_is_rejected(client: httpx.AsyncClient, biz, db) -> None:  # type: ignore[no-untyped-def]
    _, business = biz
    genuine = signed(payload(business["id"], caller_phone="+15550100123"))
    tampered = genuine["content"].replace(b"+15550100123", b"+15550100999")
    resp = await client.post(URL, content=tampered, headers=genuine["headers"])
    assert resp.status_code == 401
    assert await counts(db) == (0, 0, 0)


async def test_replayed_old_request_is_rejected(client: httpx.AsyncClient, biz) -> None:  # type: ignore[no-untyped-def]
    _, business = biz
    old = int(time.time()) - 3600
    assert (
        await client.post(URL, **signed(payload(business["id"]), timestamp=old))
    ).status_code == 401
    future = int(time.time()) + 3600
    assert (
        await client.post(URL, **signed(payload(business["id"]), timestamp=future))
    ).status_code == 401


async def test_receiver_fails_closed_when_secret_not_configured(
    client: httpx.AsyncClient, biz, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    from app.core.config import get_settings

    _, business = biz
    monkeypatch.setattr(get_settings(), "webhook_signing_secret", None)
    resp = await client.post(URL, **signed(payload(business["id"])))
    assert resp.status_code == 503
    assert resp.json()["error"]["code"] == "webhook_not_configured"


async def test_invalid_json_with_valid_signature_is_400(client: httpx.AsyncClient) -> None:
    resp = await client.post(URL, **signed(None, raw=b"{not json"))
    assert resp.status_code == 400
    assert resp.json()["error"]["code"] == "invalid_json"


@pytest.mark.parametrize(
    ("override", "field"),
    [
        ({"call_id": ""}, "call_id"),
        ({"call_id": "has space"}, "call_id"),
        ({"call_id": "x" * 129}, "call_id"),
        ({"business_id": "not-a-uuid"}, "business_id"),
        ({"caller_phone": "9876543210"}, "caller_phone"),
        ({"caller_phone": "+1 555 0100"}, "caller_phone"),
        ({"call_status": "exploded"}, "call_status"),
        ({"timestamp": "2026-01-01T10:00:00"}, "timestamp"),  # naive (no timezone)
        ({"timestamp": "not a date"}, "timestamp"),
        ({"timestamp": (datetime.now(UTC) + timedelta(hours=1)).isoformat()}, "timestamp"),
        ({"timestamp": (datetime.now(UTC) - timedelta(days=30)).isoformat()}, "timestamp"),
        ({"duration": -1}, "duration"),
        ({"duration": 10**9}, "duration"),
        ({"duration": "long"}, "duration"),
    ],
)
async def test_invalid_payload_fields_are_422(
    client: httpx.AsyncClient, biz, db, override: dict[str, Any], field: str
) -> None:  # type: ignore[no-untyped-def]
    _, business = biz
    resp = await client.post(URL, **signed(payload(business["id"], **override)))
    assert resp.status_code == 422, resp.text
    error = resp.json()["error"]
    assert error["code"] == "validation_error"
    assert field in {d["field"] for d in error["details"]}
    assert await counts(db) == (0, 0, 0)


@pytest.mark.parametrize(
    "missing", ["call_id", "business_id", "caller_phone", "call_status", "timestamp", "duration"]
)
async def test_missing_required_fields_are_422(
    client: httpx.AsyncClient, biz, missing: str
) -> None:  # type: ignore[no-untyped-def]
    _, business = biz
    body = payload(business["id"])
    del body[missing]
    resp = await client.post(URL, **signed(body))
    assert resp.status_code == 422
    assert missing in {d["field"] for d in resp.json()["error"]["details"]}


async def test_non_object_json_is_422(client: httpx.AsyncClient) -> None:
    for raw in (b"[]", b"null", b'"str"', b"42"):
        assert (await client.post(URL, **signed(None, raw=raw))).status_code == 422


async def test_validation_errors_do_not_echo_submitted_values(
    client: httpx.AsyncClient, biz
) -> None:  # type: ignore[no-untyped-def]
    _, business = biz
    resp = await client.post(
        URL, **signed(payload(business["id"], caller_phone="secret-value-123"))
    )
    assert "secret-value-123" not in resp.text


async def test_unknown_business_is_404_and_stores_nothing(client: httpx.AsyncClient, db) -> None:  # type: ignore[no-untyped-def]
    resp = await client.post(URL, **signed(payload(str(uuid.uuid4()))))
    assert resp.status_code == 404
    assert resp.json()["error"]["code"] == "unknown_business"
    assert await counts(db) == (0, 0, 0)


async def test_suspended_business_is_rejected(client: httpx.AsyncClient, biz, db) -> None:  # type: ignore[no-untyped-def]
    _, business = biz
    await db.execute(
        text("update businesses set status='suspended' where id=:i"),
        {"i": uuid.UUID(business["id"])},
    )
    await db.commit()
    assert (await client.post(URL, **signed(payload(business["id"])))).status_code == 404


async def test_oversized_body_is_413(client: httpx.AsyncClient) -> None:
    resp = await client.post(URL, **signed(None, raw=b'{"x":"' + b"a" * 20_000 + b'"}'))
    assert resp.status_code == 413


async def test_get_is_not_allowed(client: httpx.AsyncClient) -> None:
    assert (await client.get(URL)).status_code == 405


async def test_failure_midway_rolls_back_so_a_retry_can_succeed(
    client: httpx.AsyncClient, biz, db, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    """If processing crashes after the call_id is claimed, nothing may stay claimed."""
    from app.services import missed_calls

    _, business = biz
    body = payload(business["id"], call_id="call_flaky")

    async def boom(*_a: object, **_k: object) -> None:
        raise RuntimeError("db exploded")

    monkeypatch.setattr(missed_calls, "_finish", boom)
    failed = await client.post(URL, **signed(body))
    assert failed.status_code == 500
    assert failed.json()["error"]["code"] == "internal_error"
    assert "exploded" not in failed.text  # internals never leak
    assert await counts(db) == (0, 0, 0)

    monkeypatch.undo()
    retry = await client.post(URL, **signed(body))
    assert retry.json()["status"] == "processed"
    assert await counts(db) == (1, 1, 1)


# ----------------------------------------------------------- dev simulate + logs


async def test_dev_simulate_endpoint_creates_lead_for_own_business(
    client: httpx.AsyncClient, biz
) -> None:  # type: ignore[no-untyped-def]
    owner, _ = biz
    resp = await client.post("/api/v1/dev/simulate-missed-call", json={}, headers=owner.headers)
    assert resp.status_code == 200 and resp.json()["lead_created"] is True
    repeat = await client.post(
        "/api/v1/dev/simulate-missed-call",
        json={"caller_phone": "+15550100777"},
        headers=owner.headers,
    )
    again = await client.post(
        "/api/v1/dev/simulate-missed-call",
        json={"caller_phone": "+15550100777"},
        headers=owner.headers,
    )
    assert (
        repeat.json()["lead_id"] == again.json()["lead_id"]
        and again.json()["lead_created"] is False
    )
    assert (await client.get("/api/v1/leads", headers=owner.headers)).json()["total"] == 2


async def test_dev_simulate_requires_auth_and_admin_role(
    client: httpx.AsyncClient, biz, make_user, db
) -> None:  # type: ignore[no-untyped-def]
    from tests.factories import add_member

    _, business = biz
    assert (await client.post("/api/v1/dev/simulate-missed-call", json={})).status_code == 401
    agent = await make_user("agent")
    await add_member(db, uuid.UUID(business["id"]), agent.id, "agent")
    assert (
        await client.post("/api/v1/dev/simulate-missed-call", json={}, headers=agent.headers)
    ).status_code == 403


async def test_logs_never_contain_phone_numbers_or_secrets(
    client: httpx.AsyncClient, biz, caplog
) -> None:  # type: ignore[no-untyped-def]
    import logging

    _, business = biz
    caplog.set_level(logging.INFO)
    await client.post(
        URL, **signed(payload(business["id"], call_id="call_logged", caller_phone="+15550100555"))
    )
    await client.post(URL, **signed({"bad": 1}, secret="wrong"))
    text_ = " ".join(f"{r.getMessage()} {r.__dict__}" for r in caplog.records)
    assert "missed_call_processed" in text_ and "call_logged" in text_
    assert "missed_call_signature_rejected" in text_
    assert "+15550100555" not in text_
    assert WEBHOOK_SECRET not in text_
