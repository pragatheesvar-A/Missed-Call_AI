from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, StringConstraints

from app.schemas.common import E164, ApiModel, OutModel

TemplateName = Annotated[str, StringConstraints(pattern=r"^[a-z0-9_]{1,512}$")]
LanguageCode = Annotated[str, StringConstraints(pattern=r"^[a-z]{2,3}(_[A-Z]{2})?$")]
PhoneNumberId = Annotated[str, StringConstraints(pattern=r"^\d{5,20}$")]
ParamName = Literal["business_name", "customer_name", "message_text"]


class TemplateConfig(ApiModel):
    """An approved WhatsApp template and what fills its positional {{1}}, {{2}}... body variables."""

    name: TemplateName
    language: LanguageCode
    params: Annotated[list[ParamName], Field(max_length=10)] = []


class TemplatesConfig(ApiModel):
    # Sent when we start the conversation (a missed call): no customer message exists yet, so
    # WhatsApp only allows an approved template.
    missed_call_greeting: TemplateConfig | None = None
    # Sent instead of free text once the customer's 24-hour reply window has closed.
    reengagement: TemplateConfig | None = None


class ChannelIn(ApiModel):
    phone_number_id: PhoneNumberId  # Meta's "Phone number ID" (not the phone number itself)
    display_phone: E164 | None = None
    templates: TemplatesConfig = TemplatesConfig()


class ChannelOut(OutModel):
    id: UUID
    phone_number_id: str
    display_phone: str | None
    status: str  # active | error | disabled | pending
    last_error: str | None
    last_error_at: datetime | None
    templates: dict[str, dict[str, object]]


class WhatsAppStatusOut(OutModel):
    provider: str  # MESSAGING_PROVIDER
    enabled: bool  # provider == whatsapp_cloud
    credentials_configured: bool  # token, app secret and verify token all present on the server
    api_version: str
    webhook_path: str
    channel: ChannelOut | None
