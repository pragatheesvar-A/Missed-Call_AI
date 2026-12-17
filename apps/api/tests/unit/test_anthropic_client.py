"""The Claude adapter, exercised with the real Anthropic SDK against a mock HTTP transport.

No network and no API key: this pins down the exact request we send and how every kind of
response or failure is mapped.
"""

import json
from typing import Any

import httpx2
import pytest
from anthropic import AsyncAnthropic, DefaultAsyncHttpxClient

from app.core.config import Settings
from app.core.errors import AppError
from app.integrations.llm import factory
from app.integrations.llm.anthropic_client import AnthropicLLMClient
from app.integrations.llm.base import ChatMessage, LLMError, SystemBlock
from app.services.ai.schemas import TURN_JSON_SCHEMA

API_KEY = "sk-ant-test-key-do-not-leak"
SYSTEM = [SystemBlock("static rules", cache=True), SystemBlock("dynamic state")]
MESSAGES = [
    ChatMessage("user", "hi"),
    ChatMessage("assistant", "hello"),
    ChatMessage("user", "AC broken"),
]
TURN = {"reply": "Sorry to hear that", "lead": {"urgency": "normal"}}


def message_body(
    text: str, *, stop_reason: str = "end_turn", content: list[dict[str, Any]] | None = None
) -> dict[str, Any]:
    return {
        "id": "msg_test",
        "type": "message",
        "role": "assistant",
        "model": "claude-opus-5",
        "content": content if content is not None else [{"type": "text", "text": text}],
        "stop_reason": stop_reason,
        "stop_sequence": None,
        "usage": {"input_tokens": 210, "output_tokens": 64, "cache_read_input_tokens": 150},
    }


def make(handler) -> tuple[AnthropicLLMClient, list[httpx2.Request]]:  # type: ignore[no-untyped-def]
    seen: list[httpx2.Request] = []

    def wrapped(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return handler(request)

    sdk = AsyncAnthropic(
        api_key=API_KEY,
        max_retries=0,
        http_client=DefaultAsyncHttpxClient(transport=httpx2.MockTransport(wrapped)),
    )
    return AnthropicLLMClient(
        api_key=API_KEY, model="claude-opus-5", effort="medium", client=sdk
    ), seen


def ok(text: str = json.dumps(TURN)):  # type: ignore[no-untyped-def]
    return lambda _r: httpx2.Response(
        200, json=message_body(text), headers={"request-id": "req_abc123"}
    )


async def call(client: AnthropicLLMClient):  # type: ignore[no-untyped-def]
    return await client.generate_json(
        system=SYSTEM, messages=MESSAGES, schema=TURN_JSON_SCHEMA, max_tokens=4096
    )


async def test_request_shape() -> None:
    client, seen = make(ok())
    await call(client)
    request = seen[0]
    assert request.url.path == "/v1/messages"
    assert request.headers["x-api-key"] == API_KEY
    body = json.loads(request.content)
    assert body["model"] == "claude-opus-5"
    assert body["max_tokens"] == 4096
    assert [m["role"] for m in body["messages"]] == ["user", "assistant", "user"]
    assert body["system"][0] == {
        "type": "text",
        "text": "static rules",
        "cache_control": {"type": "ephemeral"},
    }
    assert body["system"][1] == {
        "type": "text",
        "text": "dynamic state",
    }  # volatile block is not cached
    assert body["output_config"]["effort"] == "medium"
    assert body["output_config"]["format"] == {"type": "json_schema", "schema": TURN_JSON_SCHEMA}
    # settings that current models reject, and tool use we don't need
    for absent in ("temperature", "top_p", "top_k", "tools", "tool_choice", "thinking"):
        assert absent not in body


async def test_successful_response_is_parsed_with_usage() -> None:
    client, _ = make(ok())
    result = await call(client)
    assert result.data == TURN
    assert (result.model, result.input_tokens, result.output_tokens, result.cache_read_tokens) == (
        "claude-opus-5",
        210,
        64,
        150,
    )
    assert result.request_id == "req_abc123"
    assert result.stop_reason == "end_turn" and result.latency_ms >= 0


@pytest.mark.parametrize(
    ("status", "kind", "retryable"),
    [
        (429, "rate_limited", True),
        (500, "api_error", True),
        (529, "api_error", True),
        (400, "api_error", False),
        (404, "api_error", False),
    ],
)
async def test_http_errors_are_mapped(status: int, kind: str, retryable: bool) -> None:
    client, _ = make(
        lambda _r: httpx2.Response(
            status, json={"type": "error", "error": {"type": "x", "message": "boom"}}
        )
    )
    with pytest.raises(LLMError) as exc:
        await call(client)
    assert (exc.value.kind, exc.value.retryable) == (kind, retryable)
    # For api_error, Anthropic's own message reaches the admin-facing exception text (never the
    # customer: every caller of generate_json falls back to a fixed, safe reply on any LLMError).
    if kind == "api_error":
        assert "boom" in str(exc.value)


@pytest.mark.parametrize("status", [401, 403])
async def test_auth_errors_are_flagged_and_never_echo_the_key(status: int) -> None:
    client, _ = make(
        lambda _r: httpx2.Response(
            status,
            json={
                "type": "error",
                "error": {"type": "authentication_error", "message": f"bad key {API_KEY}"},
            },
        )
    )
    with pytest.raises(LLMError) as exc:
        await call(client)
    assert exc.value.kind == "auth" and not exc.value.retryable
    assert API_KEY not in str(exc.value)


async def test_timeouts_and_connection_failures_are_retryable() -> None:
    def timeout(_r: httpx2.Request) -> httpx2.Response:
        raise httpx2.ReadTimeout("slow")

    def refused(_r: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("no route")

    for handler, kind in ((timeout, "timeout"), (refused, "connection")):
        client, _ = make(handler)
        with pytest.raises(LLMError) as exc:
            await call(client)
        assert exc.value.kind == kind and exc.value.retryable


async def test_refusal_and_truncation_are_distinct_errors() -> None:
    for stop, kind in (("refusal", "refusal"), ("max_tokens", "truncated")):
        client, _ = make(
            lambda _r, s=stop: httpx2.Response(
                200, json=message_body(json.dumps(TURN), stop_reason=s)
            )
        )
        with pytest.raises(LLMError) as exc:
            await call(client)
        assert exc.value.kind == kind


@pytest.mark.parametrize("text", ["not json at all", "[1, 2, 3]", '"a string"', "", "{"])
async def test_non_object_or_invalid_json_is_an_error(text: str) -> None:
    client, _ = make(ok(text))
    with pytest.raises(LLMError) as exc:
        await call(client)
    assert exc.value.kind == "invalid_json"


async def test_thinking_blocks_are_skipped_when_reading_the_answer() -> None:
    content = [
        {"type": "thinking", "thinking": "", "signature": "sig"},
        {"type": "text", "text": json.dumps(TURN)},
    ]
    client, _ = make(lambda _r: httpx2.Response(200, json=message_body("", content=content)))
    assert (await call(client)).data == TURN


# ---- factory -------------------------------------------------------------------------------


def test_factory_refuses_when_no_key_is_configured(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = Settings(
        _env_file=None, database_url="postgresql://u:p@h/d", supabase_jwt_secret="x" * 32
    )  # type: ignore[call-arg]
    monkeypatch.setattr(factory, "get_settings", lambda: settings)
    factory._build.cache_clear()
    with pytest.raises(AppError) as exc:
        factory.get_llm_client()
    assert (exc.value.status_code, exc.value.code) == (503, "ai_not_configured")
    factory._build.cache_clear()


def test_factory_builds_a_client_when_key_is_set(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = Settings(  # type: ignore[call-arg]
        _env_file=None,
        database_url="postgresql://u:p@h/d",
        supabase_jwt_secret="x" * 32,
        anthropic_api_key=API_KEY,
    )
    monkeypatch.setattr(factory, "get_settings", lambda: settings)
    factory._build.cache_clear()
    assert isinstance(factory.get_llm_client(), AnthropicLLMClient)
    factory._build.cache_clear()


def test_api_key_is_secret_in_settings_and_blank_means_unset() -> None:
    settings = Settings(  # type: ignore[call-arg]
        _env_file=None,
        database_url="postgresql://u:p@h/d",
        supabase_jwt_secret="x" * 32,
        anthropic_api_key=API_KEY,
    )
    assert API_KEY not in repr(settings) and API_KEY not in str(settings.model_dump())
    blank = Settings(
        _env_file=None,
        database_url="postgresql://u:p@h/d",
        supabase_jwt_secret="x" * 32,
        anthropic_api_key="  ",
    )  # type: ignore[call-arg]
    assert blank.anthropic_api_key is None
