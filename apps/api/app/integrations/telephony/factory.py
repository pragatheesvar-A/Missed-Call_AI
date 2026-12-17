"""Looks up the telephony adapter for a provider name (the ``{provider}`` in the webhook URL)."""

import httpx

from app.core.config import Settings
from app.integrations.telephony.base import TelephonyProvider
from app.integrations.telephony.exotel import ExotelProvider
from app.integrations.telephony.mock import MockTelephonyProvider

PROVIDER_NAMES = ("exotel", "mock")


def build_provider(
    name: str, settings: Settings, http: httpx.AsyncClient | None = None
) -> TelephonyProvider | None:
    """``None`` for an unknown name. A known provider that is not configured is returned as is:
    the route then answers 503 (fail closed) instead of 404, which tells the operator what is wrong."""
    if name == "exotel":
        return ExotelProvider(settings, http)
    if name == "mock":
        return MockTelephonyProvider(settings)
    return None


def get_telephony_http_client() -> httpx.AsyncClient | None:
    """FastAPI dependency: the HTTP client adapters use for provider API calls. Tests override it."""
    return None
