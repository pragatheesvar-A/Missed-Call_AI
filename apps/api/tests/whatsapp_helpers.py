"""Builders for WhatsApp Cloud API webhook payloads and a configured-channel harness."""

import json
import time
import uuid
from datetime import UTC, datetime
from typing import Any

import httpx
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import Settings, get_settings
from app.db.models import Conversation, Message, MessagingChannel, WebhookEvent
from app.integrations.messaging.whatsapp_cloud import sign

APP_SECRET = "test-app-secret-not-a-real-credential"
VERIFY_TOKEN = "test-verify-token-not-real"
ACCESS_TOKEN = "EAAtest-access-token-not-real"
PHONE_NUMBER_ID = "109876543210987"
CUSTOMER_WA_ID = "919876543210"  # an Indian mobile number, digits only as Meta sends it
CUSTOMER_PHONE = f"+{CUSTOMER_WA_ID}"
WEBHOOK = "/api/webhooks/whatsapp"
API = "/api/v1"


def enable_whatsapp(monkeypatch: Any, **overrides: Any) -> Settings:
    """Switch the running app to the WhatsApp provider (credentials are fake test values)."""
    settings = get_settings()
    values: dict[str, Any] = {
        "messaging_provider": "whatsapp_cloud",
        "whatsapp_access_token": SecretStr(ACCESS_TOKEN),
        "whatsapp_app_secret": SecretStr(APP_SECRET),
        "whatsapp_verify_token": SecretStr(VERIFY_TOKEN),
        "messaging_max_attempts": 5,
    }
    values.update(overrides)
    for key, value in values.items():
        monkeypatch.setattr(settings, key, value)
    return settings


def wamid() -> str:
    return f"wamid.TEST{uuid.uuid4().hex[:24]}"


def _envelope(value: dict[str, Any]) -> dict[str, Any]:
    return {
        "object": "whatsapp_business_account",
        "entry": [{"id": "1234567890", "changes": [{"field": "messages", "value": value}]}],
    }


def _metadata(phone_number_id: str) -> dict[str, str]:
    return {"display_phone_number": "15550001111", "phone_number_id": phone_number_id}


def inbound_payload(
    text: str | None = "My AC stopped cooling",
    *,
    message_id: str | None = None,
    from_wa_id: str = CUSTOMER_WA_ID,
    phone_number_id: str = PHONE_NUMBER_ID,
    kind: str = "text",
    profile_name: str = "Asha Rao",
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    message: dict[str, Any] = {
        "from": from_wa_id,
        "id": message_id or wamid(),
        "timestamp": str(int(time.time())),
        "type": kind,
    }
    if kind == "text":
        message["text"] = {"body": text}
    if extra:
        message.update(extra)
    return _envelope(
        {
            "messaging_product": "whatsapp",
            "metadata": _metadata(phone_number_id),
            "contacts": [{"profile": {"name": profile_name}, "wa_id": from_wa_id}],
            "messages": [message],
        }
    )


def status_payload(
    message_id: str,
    status: str,
    *,
    phone_number_id: str = PHONE_NUMBER_ID,
    timestamp: int | None = None,
    error_code: int | None = None,
    error_title: str = "Message failed",
    recipient: str = CUSTOMER_WA_ID,
) -> dict[str, Any]:
    item: dict[str, Any] = {
        "id": message_id,
        "status": status,
        "timestamp": str(timestamp if timestamp is not None else int(time.time())),
        "recipient_id": recipient,
    }
    if error_code is not None:
        item["errors"] = [
            {
                "code": error_code,
                "title": error_title,
                "message": error_title,
                "error_data": {"details": f"details about {recipient}"},
            }
        ]
    return _envelope(
        {
            "messaging_product": "whatsapp",
            "metadata": _metadata(phone_number_id),
            "statuses": [item],
        }
    )


async def post_webhook(
    client: httpx.AsyncClient,
    payload: Any,
    *,
    secret: str | None = APP_SECRET,
    signature: str | None = None,
    raw: bytes | None = None,
) -> httpx.Response:
    body = raw if raw is not None else json.dumps(payload).encode()
    headers = {"Content-Type": "application/json"}
    if signature is not None:
        headers["X-Hub-Signature-256"] = signature
    elif secret is not None:
        headers["X-Hub-Signature-256"] = sign(secret, body)
    return await client.post(WEBHOOK, content=body, headers=headers)


async def add_channel(
    engine: AsyncEngine,
    business_id: str | uuid.UUID,
    *,
    phone_number_id: str = PHONE_NUMBER_ID,
    templates: dict[str, Any] | None = None,
    status: str = "active",
) -> uuid.UUID:
    maker = async_sessionmaker(engine, expire_on_commit=False)
    async with maker() as session:
        channel = MessagingChannel(
            business_id=uuid.UUID(str(business_id)),
            provider="whatsapp_cloud",
            sender_id=phone_number_id,
            display_phone="+15550001111",
            templates=templates or {},
            status=status,
        )
        session.add(channel)
        await session.commit()
        return channel.id


GREETING_TEMPLATES: dict[str, Any] = {
    "missed_call_greeting": {
        "name": "missed_call_v1",
        "language": "en",
        "params": ["business_name"],
    },
    "reengagement": {"name": "follow_up_v1", "language": "en", "params": ["customer_name"]},
}


async def messages_of(
    session: AsyncSession, direction: str | None = None, **filters: Any
) -> list[Message]:
    stmt = (
        select(Message)
        .order_by(Message.created_at, Message.id)
        .execution_options(populate_existing=True)
    )
    if direction:
        stmt = stmt.where(Message.direction == direction)
    for key, value in filters.items():
        stmt = stmt.where(getattr(Message, key) == value)
    return list((await session.scalars(stmt)).all())


async def events_of(session: AsyncSession, event_type: str | None = None) -> list[WebhookEvent]:
    stmt = (
        select(WebhookEvent)
        .where(WebhookEvent.provider == "whatsapp")
        .execution_options(populate_existing=True)
    )
    if event_type:
        stmt = stmt.where(WebhookEvent.event_type == event_type)
    return list((await session.scalars(stmt.order_by(WebhookEvent.received_at))).all())


async def the_conversation(session: AsyncSession) -> Conversation:
    conv = await session.scalar(select(Conversation).execution_options(populate_existing=True))
    assert conv is not None
    return conv


def now() -> datetime:
    return datetime.now(UTC)
