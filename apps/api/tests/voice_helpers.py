"""Builders and a configured-business harness for the AI Voice webhook tests (Phase C).

Deliberately not shared with tests/telephony_helpers.py, for the same reason app.api.webhooks.voice
does not import from app.api.webhooks.telephony: the two integration families stay independent.
"""

import uuid
from dataclasses import dataclass
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.db.models import (
    Appointment,
    Business,
    BusinessPhoneNumber,
    BusinessSettings,
    Call,
    Conversation,
    Customer,
    Lead,
    Message,
    WebhookEvent,
)

SECRET = "voice-test-secret-not-a-real-credential"  # noqa: S105 - test fixture, not a real credential
VOICE_NUMBER = "+918041239999"  # the business's AI-voice-enabled number
CALLER = "+919876543210"
WEBHOOK = "/api/webhooks/voice/mock"
API = "/api/v1"


def voice_event(
    call_id: str | None = None,
    *,
    caller: str | None = CALLER,
    to: str = VOICE_NUMBER,
    status: str = "ringing",
    **extra: Any,
) -> dict[str, Any]:
    """The mock voice provider's webhook body (see app.integrations.voice.mock)."""
    body: dict[str, Any] = {
        "call_id": call_id or f"vcall-{uuid.uuid4().hex[:16]}",
        "to": to,
        "status": status,
        **extra,
    }
    if caller is not None:
        body["from"] = caller
    return body


async def post_voice(
    client: httpx.AsyncClient,
    body: Any = None,
    *,
    secret: str | None = SECRET,
    headers: dict[str, str] | None = None,
    method: str = "POST",
    path: str = WEBHOOK,
    content: bytes | None = None,
) -> httpx.Response:
    h = dict(headers or {})
    if secret is not None:
        h["x-mock-secret"] = secret
    if method == "GET":
        return await client.get(path, headers=h)
    if content is not None:
        return await client.post(
            path, content=content, headers={"Content-Type": "application/json", **h}
        )
    return await client.post(path, json=body, headers=h)


@dataclass
class Voi:
    owner: Any
    business_id: uuid.UUID
    engine: AsyncEngine

    @property
    def maker(self) -> async_sessionmaker[AsyncSession]:
        return async_sessionmaker(self.engine, expire_on_commit=False)

    async def calls(self) -> list[Call]:
        async with self.maker() as s:
            rows = await s.scalars(
                select(Call)
                .where(Call.business_id == self.business_id)
                .order_by(Call.created_at)
                .execution_options(populate_existing=True)
            )
            return list(rows.all())

    async def leads(self) -> list[Lead]:
        async with self.maker() as s:
            rows = await s.scalars(
                select(Lead)
                .where(Lead.business_id == self.business_id)
                .order_by(Lead.created_at)
                .execution_options(populate_existing=True)
            )
            return list(rows.all())

    async def customers(self) -> list[Customer]:
        async with self.maker() as s:
            rows = await s.scalars(
                select(Customer)
                .where(Customer.business_id == self.business_id)
                .execution_options(populate_existing=True)
            )
            return list(rows.all())

    async def conversations(self) -> list[Conversation]:
        async with self.maker() as s:
            rows = await s.scalars(
                select(Conversation)
                .where(Conversation.business_id == self.business_id)
                .execution_options(populate_existing=True)
            )
            return list(rows.all())

    async def messages(self) -> list[Message]:
        async with self.maker() as s:
            rows = await s.scalars(
                select(Message)
                .where(Message.business_id == self.business_id)
                .order_by(Message.created_at)
                .execution_options(populate_existing=True)
            )
            return list(rows.all())

    async def events(self) -> list[WebhookEvent]:
        async with self.maker() as s:
            rows = await s.scalars(
                select(WebhookEvent)
                .where(WebhookEvent.event_type == "voice_event")
                .order_by(WebhookEvent.received_at)
                .execution_options(populate_existing=True)
            )
            return list(rows.all())

    async def appointments(self) -> list[Appointment]:
        async with self.maker() as s:
            rows = await s.scalars(
                select(Appointment)
                .where(Appointment.business_id == self.business_id)
                .order_by(Appointment.created_at)
                .execution_options(populate_existing=True)
            )
            return list(rows.all())

    async def set_settings(self, **values: Any) -> None:
        async with self.maker() as s:
            row = await s.get(BusinessSettings, self.business_id)
            for k, v in values.items():
                setattr(row, k, v)
            await s.commit()

    async def set_owner_phone(self, phone: str | None) -> None:
        async with self.maker() as s:
            row = await s.get(Business, self.business_id)
            row.owner_phone = phone
            await s.commit()

    async def add_number(
        self,
        phone: str = VOICE_NUMBER,
        *,
        provider: str = "voice:mock",
        business_id: uuid.UUID | None = None,
    ) -> None:
        async with self.maker() as s:
            s.add(
                BusinessPhoneNumber(
                    business_id=business_id or self.business_id,
                    phone=phone,
                    provider=provider,
                    is_primary=False,
                )
            )
            await s.commit()


def enable_voice(monkeypatch: Any, **overrides: Any) -> None:
    settings = get_settings()
    for key, value in overrides.items():
        monkeypatch.setattr(settings, key, value)
