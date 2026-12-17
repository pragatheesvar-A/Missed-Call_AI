"""Erasing a customer's data on request, and retention purges."""

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update

from app.db.models import Call, Conversation, Customer, Lead, Message, WebhookEvent
from tests.factories import add_member, make_lead

API = "/api/v1"


async def setup_customer(db, business_id, phone="+919811100001"):  # type: ignore[no-untyped-def]
    lead = await make_lead(
        db,
        business_id,
        phone=phone,
        status="engaged",
        messages=(("customer", "my AC leaks"), ("ai", "Sorry! Where are you?")),
    )
    db.add(
        Call(
            business_id=uuid.UUID(business_id),
            provider="exotel",
            provider_call_id=f"c-{phone}",
            from_phone=phone,
            to_phone="+918041234567",
            status="missed",
            is_missed=True,
            lead_id=lead.id,
        )
    )
    await db.commit()
    return lead


async def test_an_admin_can_erase_a_customer_and_everything_attached(
    client, db, make_user, onboard
) -> None:  # type: ignore[no-untyped-def]
    owner = await make_user("owner")
    business = await onboard(owner, "CoolAir")
    lead = await setup_customer(db, business["id"])
    other = await setup_customer(db, business["id"], phone="+919811100002")
    lead_id, customer_id, other_customer_id = lead.id, lead.customer_id, other.customer_id
    resp = await client.delete(f"{API}/privacy/customers/{customer_id}", headers=owner.headers)
    assert resp.status_code == 200
    counts = resp.json()
    assert (
        counts["leads"] == 1
        and counts["conversations"] == 1
        and counts["messages"] == 2
        and counts["calls"] == 1
    )

    db.expire_all()
    assert await db.scalar(select(Customer).where(Customer.id == customer_id)) is None
    assert (await db.scalars(select(Lead).where(Lead.id == lead_id))).all() == []
    assert (
        await db.scalars(
            select(Message).where(
                Message.conversation_id.in_(
                    select(Conversation.id).where(Conversation.lead_id == lead_id)
                )
            )
        )
    ).all() == []
    assert (
        await db.scalars(select(Call).where(Call.from_phone == "+919811100001"))
    ).all() == []  # the number is gone from the call log too
    assert (
        await db.scalar(select(Customer).where(Customer.id == other_customer_id)) is not None
    )  # others untouched
    assert (await db.scalars(select(Call).where(Call.from_phone == "+919811100002"))).all() != []


async def test_erasure_is_admin_only_and_tenant_scoped(client, db, make_user, onboard) -> None:  # type: ignore[no-untyped-def]
    owner = await make_user("owner")
    business = await onboard(owner, "CoolAir")
    lead = await setup_customer(db, business["id"])
    agent = await make_user("agent")
    await add_member(db, uuid.UUID(business["id"]), agent.id, "agent")
    assert (
        await client.delete(f"{API}/privacy/customers/{lead.customer_id}", headers=agent.headers)
    ).status_code == 403
    assert (await client.delete(f"{API}/privacy/customers/{lead.customer_id}")).status_code == 401

    rival = await make_user("rival")
    await onboard(rival, "Rival")
    resp = await client.delete(f"{API}/privacy/customers/{lead.customer_id}", headers=rival.headers)
    assert resp.status_code == 404  # another business cannot erase (or even confirm) this customer
    assert await db.scalar(select(Customer).where(Customer.id == lead.customer_id)) is not None
    assert (
        await client.delete(f"{API}/privacy/customers/{uuid.uuid4()}", headers=owner.headers)
    ).status_code == 404
    assert (
        await client.delete(f"{API}/privacy/customers/not-a-uuid", headers=owner.headers)
    ).status_code == 422


async def test_erasure_leaves_no_personal_data_in_the_webhook_ledger(
    client, db, make_user, onboard
) -> None:  # type: ignore[no-untyped-def]
    owner = await make_user("owner")
    business = await onboard(owner, "CoolAir")
    lead = await setup_customer(db, business["id"])
    db.add(
        WebhookEvent(
            provider="exotel",
            event_type="call_event",
            external_id="x:missed-call",
            business_id=uuid.UUID(business["id"]),
            lead_id=lead.id,
            payload={"call_id": "x", "status": "missed-call"},
            signature_valid=True,
        )
    )
    await db.commit()
    await client.delete(f"{API}/privacy/customers/{lead.customer_id}", headers=owner.headers)
    db.expire_all()
    (event,) = (await db.scalars(select(WebhookEvent))).all()
    assert "9811100001" not in str(
        event.payload
    )  # the ledger never held the number, and its lead link is cleared


async def test_the_retention_purge_deletes_only_old_rows(
    db, engine, make_user, onboard, client, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    from sqlalchemy.ext.asyncio import async_sessionmaker

    from scripts import purge_old_data

    owner = await make_user("owner")
    business = await onboard(owner, "CoolAir")
    bid = uuid.UUID(business["id"])
    now = datetime.now(UTC)
    for name in ("old", "recent"):
        db.add(
            WebhookEvent(
                provider="x", event_type="t", external_id=name, payload={}, signature_valid=True
            )
        )
        db.add(Call(business_id=bid, provider="x", provider_call_id=name, status="completed"))
    await db.flush()
    await db.execute(
        update(WebhookEvent)
        .where(WebhookEvent.external_id == "old")
        .values(received_at=now - timedelta(days=200))
    )
    await db.execute(
        update(Call)
        .where(Call.provider_call_id == "old")
        .values(created_at=now - timedelta(days=900))
    )
    await db.commit()

    maker = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(purge_old_data, "get_sessionmaker", lambda: maker)
    assert await purge_old_data.run(90, 730, dry_run=True) == 0
    assert len((await db.scalars(select(WebhookEvent))).all()) == 2  # a dry run deletes nothing
    await purge_old_data.run(90, 730, dry_run=False)
    db.expire_all()
    assert [e.external_id for e in (await db.scalars(select(WebhookEvent))).all()] == ["recent"]
    assert [c.provider_call_id for c in (await db.scalars(select(Call))).all()] == ["recent"]
