"""Chooses the messaging provider from configuration."""

from functools import lru_cache

from app.core.config import Settings, get_settings
from app.core.errors import AppError
from app.integrations.messaging.base import MessagingProvider
from app.integrations.messaging.mock import MockMessagingProvider
from app.integrations.messaging.whatsapp_cloud import WhatsAppCloudProvider

# What MESSAGING_PROVIDER=simulated sends through (nothing leaves the process).
SHARED_SIMULATED = MockMessagingProvider(name="simulated")


class MessagingNotConfigured(AppError):
    def __init__(self) -> None:
        super().__init__(
            503, "messaging_not_configured", "WhatsApp is not configured on the server"
        )


@lru_cache
def _whatsapp(token: str, version: str, base: str, timeout: float) -> WhatsAppCloudProvider:
    return WhatsAppCloudProvider(
        access_token=token, api_version=version, api_base=base, timeout=timeout
    )


def build_provider(settings: Settings) -> MessagingProvider:
    if settings.messaging_provider == "simulated":
        return SHARED_SIMULATED
    if settings.whatsapp_access_token is None:
        raise MessagingNotConfigured()
    return _whatsapp(
        settings.whatsapp_access_token.get_secret_value(),
        settings.whatsapp_api_version,
        settings.whatsapp_api_base,
        settings.whatsapp_request_timeout_seconds,
    )


def get_messaging_provider() -> MessagingProvider:
    """FastAPI dependency. Tests override it with a MockMessagingProvider."""
    return build_provider(get_settings())


def get_optional_messaging_provider() -> MessagingProvider | None:
    """Like :func:`get_messaging_provider` but ``None`` when WhatsApp is not configured, for
    callers (the telephony webhook) that must keep working without it. Tests override it."""
    try:
        return build_provider(get_settings())
    except MessagingNotConfigured:
        return None
