"""Development-only sample data so the UI has something to show before Phase 2 exists.

Phone numbers use the 555-01xx range, which is reserved for fictional use.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import Conflict
from app.db.models import Conversation, Customer, Lead, Message
from app.domain import CLOSED_LEAD_STATUSES
from app.services.qualification_service import requalify_business


@dataclass(frozen=True)
class _Demo:
    phone: str
    name: str | None
    status: str
    service: str
    location: str
    urgency: str
    qualification: str
    score: int | None
    hours_ago: int
    unread: int
    chat: tuple[tuple[str, str], ...]  # (sender_type, body)


# What each demo customer wants, as the assistant would have extracted it.
_INTENT = {
    "+15550100101": "book_visit",
    "+15550100103": "ask_price",
    "+15550100104": "book_visit",
    "+15550100105": "not_interested",
}

_TEMPLATE = "Hi! Sorry we missed your call. How can we help you today?"

_DEMOS: tuple[_Demo, ...] = (
    _Demo(
        "+15550100101",
        "Priya Nair",
        "qualified",
        "AC not cooling",
        "Indiranagar, Bengaluru",
        "high",
        "qualified",
        90,
        2,
        1,
        (
            ("ai", _TEMPLATE),
            ("customer", "My AC stopped cooling since morning"),
            ("ai", "Sorry to hear that! Could I have your name and area?"),
            ("customer", "Priya, Indiranagar. Can someone come tomorrow morning?"),
        ),
    ),
    _Demo(
        "+15550100102",
        None,
        "contacted",
        "",
        "",
        "normal",
        "pending",
        None,
        5,
        0,
        (("ai", _TEMPLATE),),
    ),
    _Demo(
        "+15550100103",
        "Ravi Kumar",
        "engaged",
        "Leaking kitchen tap",
        "",
        "normal",
        "pending",
        40,
        8,
        2,
        (
            ("ai", _TEMPLATE),
            ("customer", "Kitchen tap is leaking badly"),
            ("ai", "Understood. What's your address?"),
            ("customer", "Will share in a bit"),
        ),
    ),
    _Demo(
        "+15550100104",
        "Meena Iyer",
        "booked",
        "Washing machine repair",
        "Koramangala, Bengaluru",
        "normal",
        "qualified",
        85,
        30,
        0,
        (
            ("ai", _TEMPLATE),
            ("customer", "Washing machine won't drain"),
            ("ai", "We can visit Friday 4pm. Does that work?"),
            ("customer", "Yes please"),
        ),
    ),
    _Demo(
        "+15550100105",
        "Arjun Rao",
        "lost",
        "Switchboard repair",
        "Whitefield, Bengaluru",
        "low",
        "disqualified",
        10,
        72,
        0,
        (
            ("ai", _TEMPLATE),
            ("customer", "How much do you charge for a visit?"),
            ("ai", "Visits start at 300."),
            ("customer", "Too expensive, thanks"),
        ),
    ),
    _Demo("+15550100106", None, "new", "", "", "normal", "pending", None, 1, 0, ()),
)


async def seed_demo_data(session: AsyncSession, business_id: UUID) -> int:
    existing = await session.scalar(
        select(func.count(Lead.id)).where(Lead.business_id == business_id)
    )
    if existing:
        raise Conflict("This business already has leads; demo data was not added", code="not_empty")

    now = datetime.now(UTC)
    for demo in _DEMOS:
        created = now - timedelta(hours=demo.hours_ago)
        sent_at = [created + timedelta(minutes=2 * i) for i in range(len(demo.chat))]

        customer = Customer(business_id=business_id, phone=demo.phone, name=demo.name)
        session.add(customer)
        await session.flush()

        closed = demo.status in CLOSED_LEAD_STATUSES
        lead = Lead(
            business_id=business_id,
            customer_id=customer.id,
            source="missed_call",
            status=demo.status,
            customer_name=demo.name,
            service_type=demo.service or None,
            location=demo.location or None,
            urgency=demo.urgency,
            customer_intent=_INTENT.get(demo.phone),
            missed_call_at=created,
            closed_at=created if closed else None,
            created_at=created,
        )
        session.add(lead)
        await session.flush()

        last_inbound = [
            t for (sender, _), t in zip(demo.chat, sent_at, strict=True) if sender == "customer"
        ]
        conversation = Conversation(
            business_id=business_id,
            lead_id=lead.id,
            customer_id=customer.id,
            status="closed" if closed else "open",
            unread_count=demo.unread,
            last_message_at=sent_at[-1] if sent_at else None,
            last_message_preview=demo.chat[-1][1][:200] if demo.chat else None,
            last_inbound_at=last_inbound[-1] if last_inbound else None,
            created_at=created,
        )
        session.add(conversation)
        await session.flush()

        for i, ((sender, body), at) in enumerate(zip(demo.chat, sent_at, strict=True)):
            session.add(
                Message(
                    business_id=business_id,
                    conversation_id=conversation.id,
                    direction="inbound" if sender == "customer" else "outbound",
                    sender_type=sender,
                    message_type="template" if i == 0 else "text",
                    template_name="missed_call_greeting" if i == 0 else None,
                    body=body,
                    status="received" if sender == "customer" else "delivered",
                    provider="demo",
                    created_at=at,
                )
            )
    await session.flush()
    await requalify_business(session, business_id)
    await session.commit()
    return len(_DEMOS)
