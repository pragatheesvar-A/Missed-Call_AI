from collections.abc import Callable
from functools import lru_cache

from app.core.config import get_settings
from app.core.errors import AppError
from app.integrations.llm.anthropic_client import AnthropicLLMClient
from app.integrations.llm.base import LLMClient


class AINotConfigured(AppError):
    def __init__(self) -> None:
        super().__init__(503, "ai_not_configured", "The AI assistant is not configured")


@lru_cache
def _build() -> LLMClient | None:
    settings = get_settings()
    if settings.anthropic_api_key is None:
        return None
    return AnthropicLLMClient(
        api_key=settings.anthropic_api_key.get_secret_value(),
        model=settings.anthropic_model,
        effort=settings.anthropic_effort,
        timeout=settings.ai_request_timeout_seconds,
    )


@lru_cache
def _build_fast() -> LLMClient | None:
    """Haiku client for high-frequency, latency-sensitive operations (qualification replies)."""
    settings = get_settings()
    if settings.anthropic_api_key is None:
        return None
    return AnthropicLLMClient(
        api_key=settings.anthropic_api_key.get_secret_value(),
        model=settings.anthropic_model_fast,
        effort="low",
        timeout=settings.ai_request_timeout_seconds,
    )


def get_llm_client() -> LLMClient:
    """FastAPI dependency. Tests override it with a scripted fake."""
    client = _build()
    if client is None:
        raise AINotConfigured()
    return client


def get_llm_client_fast() -> LLMClient:
    """Fast (Haiku) client for qualification replies. Falls back to main client if unconfigured."""
    client = _build_fast() or _build()
    if client is None:
        raise AINotConfigured()
    return client


def get_llm_resolver() -> Callable[[], LLMClient]:
    """For code that must not fail the whole request when the AI is unconfigured (webhook
    follow-ups): call the returned function and handle ``AINotConfigured``. Tests override this."""
    return get_llm_client


def get_llm_resolver_fast() -> Callable[[], LLMClient]:
    """Fast-model resolver for webhook qualification follow-ups."""
    return get_llm_client_fast
