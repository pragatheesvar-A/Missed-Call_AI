from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import Select, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.errors import AppError, NotFound
from app.db.models import Conversation, Message
from app.services.messaging.outbound import delivery_fields


def _filtered(stmt: Select, business_id: UUID, unread_only: bool, status: str | None) -> Select:  # type: ignore[type-arg]
    stmt = stmt.where(Conversation.business_id == business_id)
    if unread_only:
        stmt = stmt.where(Conversation.unread_count > 0)
    if status:
        stmt = stmt.where(Conversation.status == status)
    return stmt


async def list_conversations(
    session: AsyncSession,
    business_id: UUID,
    *,
    unread_only: bool,
    status: str | None,
    limit: int,
    offset: int,
) -> tuple[list[Conversation], int]:
    total = await session.scalar(
        _filtered(select(func.count(Conversation.id)), business_id, unread_only, status)
    )
    stmt = (
        _filtered(select(Conversation), business_id, unread_only, status)
        .options(selectinload(Conversation.customer), selectinload(Conversation.lead))
        .order_by(Conversation.last_message_at.desc().nulls_last(), Conversation.id)
        .limit(limit)
        .offset(offset)
    )
    return list((await session.scalars(stmt)).all()), total or 0


async def get_conversation(
    session: AsyncSession, business_id: UUID, conversation_id: UUID
) -> Conversation:
    stmt = (
        select(Conversation)
        .where(Conversation.id == conversation_id, Conversation.business_id == business_id)
        .options(selectinload(Conversation.customer), selectinload(Conversation.lead))
    )
    conversation = await session.scalar(stmt.execution_options(populate_existing=True))
    if conversation is None:
        raise NotFound("Conversation not found")
    return conversation


async def list_messages(
    session: AsyncSession, business_id: UUID, conversation_id: UUID, *, limit: int
) -> list[Message]:
    """Latest ``limit`` messages, oldest first."""
    await get_conversation(session, business_id, conversation_id)  # 404 for other tenants' ids
    stmt = (
        select(Message)
        .where(Message.conversation_id == conversation_id, Message.business_id == business_id)
        .order_by(Message.created_at.desc(), Message.id.desc())
        .limit(limit)
    )
    rows = (await session.scalars(stmt)).all()
    return list(reversed(rows))


async def mark_read(session: AsyncSession, business_id: UUID, conversation_id: UUID) -> None:
    await get_conversation(session, business_id, conversation_id)
    await session.execute(
        update(Conversation)
        .where(Conversation.id == conversation_id, Conversation.business_id == business_id)
        .values(unread_count=0)
    )
    await session.commit()


async def set_assistant(
    session: AsyncSession, business_id: UUID, conversation_id: UUID, *, enabled: bool
) -> Conversation:
    """Owner takeover (``enabled=False``) or hand-back (``enabled=True``).

    Handing back also clears the "needs a person" flag: the owner has dealt with it.
    """
    conversation = await get_conversation(session, business_id, conversation_id)
    conversation.ai_enabled = enabled
    if enabled:
        conversation.needs_human = False
        conversation.handoff_reason = None
        conversation.handoff_at = None
    await session.commit()
    return await get_conversation(session, business_id, conversation_id)


async def send_owner_reply(
    session: AsyncSession, business_id: UUID, conversation_id: UUID, body: str
) -> Message:
    """A person answers the customer from the app.

    The message is queued like every other outbound message (the dispatcher delivers it, applying
    the WhatsApp 24-hour window and templates), so nothing here claims it was delivered. Replying
    is a takeover: the assistant stays off until the owner hands the conversation back, and the
    "needs a person" flag is cleared because a person has now answered.
    """
    conversation = await get_conversation(session, business_id, conversation_id)
    if conversation.customer.opted_out_at is not None:
        raise AppError(
            409,
            "customer_opted_out",
            "This customer asked not to be messaged, so a reply cannot be sent.",
        )
    now = datetime.now(UTC)
    message = Message(
        business_id=business_id,
        conversation_id=conversation.id,
        direction="outbound",
        sender_type="owner",
        message_type="text",
        body=body,
        created_at=now,
        **delivery_fields(now, conversation.customer.phone),
    )
    session.add(message)
    conversation.ai_enabled = False
    conversation.needs_human = False
    conversation.unread_count = 0
    conversation.last_outbound_at = now
    conversation.last_message_at = now
    conversation.last_message_preview = body[:200]
    lead = conversation.lead
    if lead.first_response_at is None:
        lead.first_response_at = now
    if lead.status == "new":
        lead.status = "contacted"
    await session.commit()
    await session.refresh(message)
    return message
