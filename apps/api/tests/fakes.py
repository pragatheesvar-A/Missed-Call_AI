"""A scripted stand-in for Claude.

Each test supplies the structured output the model would return for each turn. That verifies
everything *around* the model (prompt content, validation, guardrails, safety nets, state merging,
persistence, escalation). It does not, and cannot, verify Claude's own judgement; the opt-in
`tests/live` suite exists for that.
"""

import asyncio
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from app.integrations.llm.base import ChatMessage, LLMError, LLMResult, SystemBlock


@dataclass
class Call:
    system: list[SystemBlock]
    messages: list[ChatMessage]
    schema: dict[str, Any]
    max_tokens: int

    @property
    def system_text(self) -> str:
        return "\n".join(block.text for block in self.system)

    @property
    def dynamic_text(self) -> str:
        """The per-conversation block (business context + known/missing state)."""
        return self.system[-1].text


Item = dict[str, Any] | Exception | Callable[[Call], dict[str, Any]]


class FakeLLM:
    def __init__(self, *script: Item) -> None:
        self.script: list[Item] = list(script)
        self.calls: list[Call] = []

    def queue(self, *items: Item) -> None:
        self.script.extend(items)

    async def generate_json(
        self,
        *,
        system: Sequence[SystemBlock],
        messages: Sequence[ChatMessage],
        schema: dict[str, Any],
        max_tokens: int,
    ) -> LLMResult:
        call = Call(list(system), list(messages), schema, max_tokens)
        self.calls.append(call)
        await asyncio.sleep(0)  # yield to the loop, as a real network call would
        if not self.script:
            raise AssertionError("FakeLLM script exhausted: the engine made an unexpected call")
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        data = item(call) if callable(item) else item
        return LLMResult(
            data=data,
            model="fake-model",
            input_tokens=120,
            output_tokens=45,
            latency_ms=7,
            request_id=f"req_fake_{len(self.calls)}",
            stop_reason="end_turn",
        )


def turn(reply: str, **lead: Any) -> dict[str, Any]:
    """Build a model output. Any lead field not given is 'not stated this turn'."""
    info: dict[str, Any] = {
        "customer_name": None,
        "service_requested": None,
        "location": None,
        "preferred_date": None,
        "preferred_time": None,
        "urgency": "normal",
        "lead_status": "engaged",
        "customer_intent": "unclear",
        "needs_human": False,
        "handoff_reason": None,
    }
    info.update(lead)
    return {"reply": reply, "lead": info}


def llm_error(kind: str = "timeout") -> LLMError:
    return LLMError(f"simulated {kind}", kind=kind, retryable=True)
