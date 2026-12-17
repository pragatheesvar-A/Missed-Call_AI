"""Builders and a configured-business harness for telephony webhook tests."""

import uuid
from dataclasses import dataclass
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.db.models import BusinessPhoneNumber, BusinessSettings, Call, Customer, Lead, WebhookEvent

TOKEN = "exotel-test-token-not-a-real-credential"  # matches tests/conftest.py
EXOPHONE = "+918041234567"  # the business's Exotel number (a Bengaluru landline-style ExoPhone)
CALLER = "+919876543210"
WEBHOOK = "/api/webhooks/telephony/exotel"
API = "/api/v1"


def missed_call_form(
    call_sid: str | None = None,
    *,
    caller: str = CALLER,
    to: str = EXOPHONE,
    status: str = "missed-call",
    **extra: str,
) -> dict[str, str]:
    """The documented Exotel Missed Call webhook (plus any extra fields)."""
    return {
        "CallSid": call_sid or f"call-{uuid.uuid4().hex[:16]}",
        "From": caller,
        "To": to,
        "Status": status,
        "DateCreated": "2026-09-20 10:00:00",
        **extra,
    }


def passthru_form(
    call_sid: str,
    *,
    status: str,
    caller: str = CALLER,
    to: str = EXOPHONE,
    direction: str = "incoming",
    **extra: str,
) -> dict[str, str]:
    return {
        "CallSid": call_sid,
        "CallFrom": caller,
        "CallTo": to,
        "Direction": direction,
        "CallStatus": status,
        "CurrentTime": "2026-09-20 10:00:00",
        **extra,
    }


async def post_exotel(
    client: httpx.AsyncClient,
    form: dict[str, str] | None = None,
    *,
    token: str | None = TOKEN,
    headers: dict[str, str] | None = None,
    method: str = "POST",
    path: str = WEBHOOK,
    content: bytes | None = None,
    extra_query: dict[str, str] | None = None,
) -> httpx.Response:
    params = dict(extra_query or {})
    if token is not None:
        params["token"] = token
    if method == "GET":
        return await client.get(path, params={**params, **(form or {})}, headers=headers)
    body = content if content is not None else httpx.QueryParams(form or {}).__str__().encode()
    return await client.post(
        path,
        params=params,
        content=body,
        headers={"Content-Type": "application/x-www-form-urlencoded", **(headers or {})},
    )


@dataclass
class Tel:
    owner: Any
    business_id: uuid.UUID
    engine: AsyncEngine

    @property
    def maker(self) -> async_sessionmaker[AsyncSession]:
        return async_sessionmaker(self.engine, expire_on_commit=False)

    async def confirm_consent(self, client: httpx.AsyncClient) -> None:
        resp = await client.put(
            f"{API}/integrations/telephony/consent",
            json={"basis": "Callers hear a WhatsApp follow-up notice in the call flow"},
            headers=self.owner.headers,
        )
        assert resp.status_code == 200, resp.text

    async def calls(self) -> list[Call]:
        async with self.maker() as s:
            rows = await s.scalars(
                select(Call).order_by(Call.created_at).execution_options(populate_existing=True)
            )
            return list(rows.all())

    async def leads(self) -> list[Lead]:
        async with self.maker() as s:
            rows = await s.scalars(
                select(Lead).order_by(Lead.created_at).execution_options(populate_existing=True)
            )
            return list(rows.all())

    async def customers(self) -> list[Customer]:
        async with self.maker() as s:
            rows = await s.scalars(select(Customer).execution_options(populate_existing=True))
            return list(rows.all())

    async def events(self, provider: str = "exotel") -> list[WebhookEvent]:
        async with self.maker() as s:
            rows = await s.scalars(
                select(WebhookEvent)
                .where(WebhookEvent.provider == provider)
                .order_by(WebhookEvent.received_at)
                .execution_options(populate_existing=True)
            )
            return list(rows.all())

    async def set_settings(self, **values: Any) -> None:
        async with self.maker() as s:
            row = await s.get(BusinessSettings, self.business_id)
            for k, v in values.items():
                setattr(row, k, v)
            await s.commit()

    async def add_number(
        self, phone: str, *, provider: str = "exotel", business_id: uuid.UUID | None = None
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


def enable_telephony(monkeypatch: Any, **overrides: Any) -> None:
    settings = get_settings()
    for key, value in overrides.items():
        monkeypatch.setattr(settings, key, value)
