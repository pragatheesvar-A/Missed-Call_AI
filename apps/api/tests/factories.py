"""Helpers that insert rows directly, bypassing the API, to arrange test state."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import BusinessMember, Conversation, Customer, Lead, Message


async def add_member(
    db: AsyncSession, business_id: uuid.UUID, user_id: uuid.UUID, role: str
) -> None:
    db.add(BusinessMember(business_id=business_id, user_id=user_id, role=role))
    await db.commit()


async def make_lead(
    db: AsyncSession,
    business_id: str | uuid.UUID,
    *,
    phone: str = "+15550100001",
    status: str = "new",
    with_conversation: bool = True,
    unread: int = 0,
    messages: tuple[tuple[str, str], ...] = (),
    created_at: datetime | None = None,
    customer_id: uuid.UUID | None = None,
    **lead_fields: Any,
) -> Lead:
    bid = uuid.UUID(str(business_id))
    created = created_at or datetime.now(UTC)
    if customer_id is None:
        customer = Customer(business_id=bid, phone=phone)
        db.add(customer)
        await db.flush()
        customer_id = customer.id
    lead = Lead(
        business_id=bid, customer_id=customer_id, status=status, created_at=created, **lead_fields
    )
    db.add(lead)
    await db.flush()

    if with_conversation:
        last = created + timedelta(minutes=len(messages))
        conv = Conversation(
            business_id=bid,
            lead_id=lead.id,
            customer_id=customer_id,
            unread_count=unread,
            last_message_at=last if messages else None,
            last_message_preview=messages[-1][1] if messages else None,
        )
        db.add(conv)
        await db.flush()
        for i, (sender, body) in enumerate(messages):
            db.add(
                Message(
                    business_id=bid,
                    conversation_id=conv.id,
                    direction="inbound" if sender == "customer" else "outbound",
                    sender_type=sender,
                    body=body,
                    created_at=created + timedelta(minutes=i),
                )
            )
    await db.commit()
    return lead
