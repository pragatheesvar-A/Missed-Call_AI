"""Drivers for engine-level tests. Each call uses a fresh DB session, like a real request would."""

import uuid
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker
from sqlalchemy.orm import selectinload

from app.core.config import get_settings
from app.db.models import Conversation, Lead, Message
from app.schemas.webhooks import MissedCallWebhook
from app.services.ai.engine import TurnResult, handle_customer_message
from app.services.missed_calls import process_missed_call
from tests.fakes import FakeLLM

TRANSCRIPTS: dict[str, list[dict[str, Any]]] = {}


def today() -> date:
    return datetime.now(UTC).date()


def in_days(n: int) -> str:
    return (today() + timedelta(days=n)).isoformat()


@dataclass
class Snapshot:
    lead: Lead
    conversation: Conversation
    messages: list[Message]

    @property
    def bodies(self) -> list[tuple[str, str]]:
        return [(m.sender_type, m.body) for m in self.messages]


@dataclass
class Env:
    engine: AsyncEngine
    business_id: uuid.UUID
    business_name: str
    llm: FakeLLM
    lead_id: uuid.UUID | None = None
    conversation_id: uuid.UUID | None = None
    transcript: list[dict[str, Any]] = field(default_factory=list)
    calendar: Any = None  # a MockCalendarProvider enables the booking flow

    @property
    def maker(self) -> async_sessionmaker[Any]:
        return async_sessionmaker(self.engine, expire_on_commit=False)

    async def open(self, phone: str = "+15550100123") -> "Env":
        """Simulate the missed call: creates the lead and the conversation with its opening message."""
        async with self.maker() as session:
            result = await process_missed_call(
                session,
                MissedCallWebhook(
                    call_id=f"call_{uuid.uuid4().hex[:10]}",
                    business_id=self.business_id,
                    caller_phone=phone,
                    call_status="missed",
                    timestamp=datetime.now(UTC),
                    duration=0,
                ),
            )
        self.lead_id, self.conversation_id = result.lead_id, result.conversation_id
        snap = await self.snap()
        self.transcript.append(
            {"role": "assistant", "text": snap.messages[0].body, "note": "opening template"}
        )
        return self

    async def say(self, text: str) -> TurnResult:
        assert self.conversation_id is not None
        async with self.maker() as session:
            result = await handle_customer_message(
                session,
                self.llm,
                get_settings(),
                business_id=self.business_id,
                conversation_id=self.conversation_id,
                text=text,
                calendar_factory=(lambda _c: self.calendar) if self.calendar is not None else None,
            )
        self.transcript.append({"role": "customer", "text": text})
        if result.assistant_message is not None:
            self.transcript.append(
                {
                    "role": "assistant",
                    "text": result.assistant_message.body,
                    "by": result.handled_by,
                    "extracted": result.extracted.model_dump(mode="json")
                    if result.extracted
                    else None,
                    "missing": result.missing,
                    "needs_human": result.needs_human,
                }
            )
        else:
            self.transcript.append(
                {"role": "system", "text": f"(no reply: handled_by={result.handled_by})"}
            )
        return result

    async def snap(self) -> Snapshot:
        async with self.maker() as session:
            conversation = await session.scalar(
                select(Conversation)
                .where(Conversation.id == self.conversation_id)
                .options(selectinload(Conversation.lead))
            )
            assert conversation is not None
            messages = (
                await session.scalars(
                    select(Message)
                    .where(Message.conversation_id == self.conversation_id)
                    .order_by(Message.created_at, Message.id)
                )
            ).all()
            return Snapshot(conversation.lead, conversation, list(messages))
