"""Claude adapter (Anthropic SDK). Backend-only: the API key never leaves this process.

Structured output uses ``output_config.format`` (JSON schema), so the response text is guaranteed
to be valid JSON of the requested shape; semantic validation still happens in the engine.
"""

import json
import logging
import time
from collections.abc import Sequence
from typing import Any

import anthropic
from anthropic import AsyncAnthropic

from app.integrations.llm.base import ChatMessage, LLMError, LLMResult, SystemBlock

logger = logging.getLogger(__name__)


def _status_error_detail(exc: anthropic.APIStatusError) -> str | None:
    """Anthropic's own ``error.message`` from the response body, if present. Safe: it is text
    Anthropic itself chose to return (e.g. "model not found", "credit balance too low"), never
    anything derived from the request (so never the key)."""
    body = exc.body if isinstance(exc.body, dict) else {}
    message = (body.get("error") or {}).get("message") if isinstance(body, dict) else None
    return message[:300] if isinstance(message, str) else None


class AnthropicLLMClient:
    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        effort: str = "medium",
        timeout: float = 30.0,
        client: AsyncAnthropic | None = None,
    ) -> None:
        self._model = model
        self._effort = effort
        # One SDK-level retry for transient errors; the engine adds its own bounded retry on top
        # for invalid output, so worst-case latency stays predictable.
        self._client = client or AsyncAnthropic(api_key=api_key, timeout=timeout, max_retries=1)

    async def generate_json(
        self,
        *,
        system: Sequence[SystemBlock],
        messages: Sequence[ChatMessage],
        schema: dict[str, Any],
        max_tokens: int,
    ) -> LLMResult:
        system_blocks: list[dict[str, Any]] = []
        for block in system:
            item: dict[str, Any] = {"type": "text", "text": block.text}
            if block.cache:
                item["cache_control"] = {"type": "ephemeral"}
            system_blocks.append(item)

        request: dict[str, Any] = {
            "model": self._model,
            "max_tokens": max_tokens,
            "system": system_blocks,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            "output_config": {
                "effort": self._effort,
                "format": {"type": "json_schema", "schema": schema},
            },
        }
        started = time.perf_counter()
        try:
            response = await self._client.messages.create(**request)
        except anthropic.APITimeoutError as exc:
            raise LLMError("Claude request timed out", kind="timeout", retryable=True) from exc
        except anthropic.APIConnectionError as exc:
            raise LLMError("Cannot reach Claude", kind="connection", retryable=True) from exc
        except anthropic.RateLimitError as exc:
            raise LLMError("Claude rate limit", kind="rate_limited", retryable=True) from exc
        except (anthropic.AuthenticationError, anthropic.PermissionDeniedError) as exc:
            # A configuration problem: log loudly, without echoing anything from the response.
            logger.error("anthropic_auth_failed", extra={"status": exc.status_code})
            raise LLMError("Claude credentials rejected", kind="auth") from exc
        except anthropic.APIStatusError as exc:
            # Anthropic's own error message (never the key or a request body) - worth keeping for an
            # admin running `check_ai --live` or reading logs, who otherwise only sees a bare status
            # code and has to guess whether it is a bad model name, a billing problem, or something
            # else. Never forwarded to a customer: every caller falls back to a fixed, safe reply.
            detail = _status_error_detail(exc)
            logger.error(
                "anthropic_api_error",
                extra={
                    "status": exc.status_code,
                    "request_id": getattr(exc, "request_id", None),
                    "detail": detail,
                },
            )
            raise LLMError(
                f"Claude API error {exc.status_code}" + (f": {detail}" if detail else ""),
                kind="api_error",
                retryable=exc.status_code >= 500,
            ) from exc
        latency_ms = round((time.perf_counter() - started) * 1000)

        if response.stop_reason == "refusal":
            raise LLMError("Claude declined to answer", kind="refusal")
        if response.stop_reason == "max_tokens":
            raise LLMError("Claude output was truncated", kind="truncated")

        text = next((b.text for b in response.content if b.type == "text"), "")
        try:
            data = json.loads(text)
        except ValueError as exc:
            raise LLMError("Claude returned invalid JSON", kind="invalid_json") from exc
        if not isinstance(data, dict):
            raise LLMError("Claude returned a non-object", kind="invalid_json")

        usage = response.usage
        return LLMResult(
            data=data,
            model=response.model,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            cache_read_tokens=getattr(usage, "cache_read_input_tokens", 0) or 0,
            latency_ms=latency_ms,
            request_id=response._request_id,
            stop_reason=response.stop_reason,
        )
