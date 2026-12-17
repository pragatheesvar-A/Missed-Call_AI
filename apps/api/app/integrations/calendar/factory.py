"""Chooses the calendar implementation for a stored connection."""

from collections.abc import Callable

from app.core.config import get_settings
from app.core.crypto import CryptoError, decrypt_text, encrypt_text
from app.db.models import CalendarConnection
from app.integrations.calendar.base import CalendarError, CalendarProvider
from app.integrations.calendar.google import GoogleCalendarProvider
from app.integrations.calendar.mock import SHARED_MOCK

CalendarProviderFactory = Callable[[CalendarConnection], CalendarProvider]


def default_calendar_factory(connection: CalendarConnection) -> CalendarProvider:
    settings = get_settings()
    if connection.provider == "mock":
        if settings.is_production:
            raise CalendarError(
                "The mock calendar is disabled in production", kind="not_configured"
            )
        return SHARED_MOCK
    if settings.google_client_id is None or settings.google_client_secret is None:
        raise CalendarError("Google Calendar credentials are not configured", kind="not_configured")
    if not connection.refresh_token_encrypted:
        raise CalendarError("Calendar is not connected", kind="auth_revoked")
    try:
        refresh = decrypt_text(connection.refresh_token_encrypted)
    except CryptoError as exc:
        raise CalendarError(
            "Stored calendar credentials are unreadable", kind="auth_revoked"
        ) from exc
    return GoogleCalendarProvider(
        client_id=settings.google_client_id,
        client_secret=settings.google_client_secret.get_secret_value(),
        refresh_token=refresh,
    )


def persist_rotated_refresh(connection: CalendarConnection, provider: CalendarProvider) -> None:
    """If Google rotated the refresh token, encrypt the new one onto this tenant's row."""
    consume = getattr(provider, "consume_rotated_refresh", None)
    if not callable(consume):
        return
    token = consume()
    if isinstance(token, str) and token:
        connection.refresh_token_encrypted = encrypt_text(token)


def get_calendar_factory() -> CalendarProviderFactory:
    """FastAPI dependency; tests override it to inject a MockCalendarProvider."""
    return default_calendar_factory
