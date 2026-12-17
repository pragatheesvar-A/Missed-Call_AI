import uuid
from collections.abc import Awaitable, Callable
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Appointment, CalendarConnection, Conversation, Message
from app.integrations.calendar.base import CalendarEvent
from app.integrations.calendar.mock import MockCalendarProvider
from tests.conftest import TestUser
from tests.factories import make_lead

API = "/api/v1"


async def connect_calendar(
    db: AsyncSession, business_id: str, *, status: str = "active"
) -> CalendarConnection:
    conn = CalendarConnection(
        business_id=uuid.UUID(business_id), provider="mock", calendar_id="cal-1", status=status
    )
    db.add(conn)
    await db.commit()
    return conn


async def new_lead(db: AsyncSession, business_id: str, n: int = 1, **fields: Any):  # type: ignore[no-untyped-def]
    base: dict[str, Any] = {
        "status": "qualified",
        "customer_name": f"Customer {n}",
        "service_type": "AC repair",
        "location": "Indiranagar, Bengaluru",
    }
    base.update(fields)
    return await make_lead(db, business_id, phone=f"+1555010{n:04d}", **base)


async def open_slots(
    client: httpx.AsyncClient, user: TestUser, n: int = 6, **params: Any
) -> list[dict[str, Any]]:
    resp = await client.get(
        f"{API}/availability", params={"max_slots": n, **params}, headers=user.headers
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["slots"]  # type: ignore[no-any-return]


async def book(
    client: httpx.AsyncClient, user: TestUser, lead_id: Any, starts_at: str, **extra: Any
) -> httpx.Response:
    return await client.post(
        f"{API}/appointments",
        json={"lead_id": str(lead_id), "starts_at": starts_at, **extra},
        headers=user.headers,
    )


async def appointments(db: AsyncSession, **filters: Any) -> list[Appointment]:
    stmt = (
        select(Appointment)
        .order_by(Appointment.created_at)
        .execution_options(populate_existing=True)
    )
    for key, value in filters.items():
        stmt = stmt.where(getattr(Appointment, key) == value)
    return list((await db.scalars(stmt)).all())


async def conversation_bodies(db: AsyncSession, lead_id: Any) -> list[str]:
    conv = await db.scalar(select(Conversation).where(Conversation.lead_id == lead_id))
    if conv is None:
        return []
    rows = await db.scalars(
        select(Message)
        .where(Message.conversation_id == conv.id)
        .order_by(Message.created_at, Message.id)
        .execution_options(populate_existing=True)
    )
    return [m.body for m in rows]


class SpyCalendar(MockCalendarProvider):
    """A mock calendar that runs a callback at the exact moment an event is created, so a test
    can inspect what the database and conversation look like *before* the calendar confirms."""

    on_create: Callable[[], Awaitable[None]] | None = None

    async def create_event(self, **kwargs: Any) -> CalendarEvent:
        if self.on_create is not None:
            await self.on_create()
        return await super().create_event(**kwargs)
