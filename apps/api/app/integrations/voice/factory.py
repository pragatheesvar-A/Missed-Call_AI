"""Looks up the voice adapter for a provider name (the ``{provider}`` in the voice webhook URL).

Mirrors ``app.integrations.telephony.factory``. Only "mock" exists today (Phase B); a real vendor
is added in a later phase as one more adapter, without changing this lookup shape.
"""

from app.core.config import Settings
from app.integrations.voice.base import VoiceProvider
from app.integrations.voice.mock import MockVoiceProvider

PROVIDER_NAMES = ("mock",)


def build_provider(name: str, settings: Settings) -> VoiceProvider | None:
    """``None`` for an unknown name. A known provider that is not configured is returned as is:
    the route then answers 503 (fail closed) instead of 404, which tells the operator what is
    wrong."""
    if name == "mock":
        return MockVoiceProvider(settings)
    return None
