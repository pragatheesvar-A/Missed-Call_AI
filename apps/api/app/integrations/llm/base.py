"""Provider-neutral LLM interface used by the conversation engine.

The engine only needs one capability: given a system prompt, a chat history and a JSON schema,
return an object that conforms to the schema. That keeps the engine independent of the SDK and
lets tests inject a scripted fake.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol


@dataclass(frozen=True)
class ChatMessage:
    role: Literal["user", "assistant"]
    content: str


@dataclass(frozen=True)
class SystemBlock:
    text: str
    cache: bool = False  # hint: this block is stable across requests and worth prompt-caching


@dataclass(frozen=True)
class LLMResult:
    data: dict[str, Any]
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    latency_ms: int = 0
    request_id: str | None = None
    stop_reason: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)


class LLMError(Exception):
    """The model could not produce a usable answer. ``kind`` is stable and safe to log."""

    def __init__(self, message: str, *, kind: str = "error", retryable: bool = False) -> None:
        super().__init__(message)
        self.kind = kind
        self.retryable = retryable


class LLMClient(Protocol):
    async def generate_json(
        self,
        *,
        system: Sequence[SystemBlock],
        messages: Sequence[ChatMessage],
        schema: dict[str, Any],
        max_tokens: int,
    ) -> LLMResult: ...
