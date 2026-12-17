"""Check that the AI assistant is configured, and optionally that Anthropic accepts the key.

    python -m scripts.check_ai            # configuration only: no network, no cost
    python -m scripts.check_ai --live     # also sends ONE tiny request to Claude (a fraction of a cent)

Reads ANTHROPIC_API_KEY from the environment or apps/api/.env. It never prints the key.
Exit code 0 = usable, 1 = not.
"""

import argparse
import asyncio
import sys

from app.core.config import get_settings
from app.integrations.llm.anthropic_client import AnthropicLLMClient
from app.integrations.llm.base import ChatMessage, LLMError, SystemBlock
from app.integrations.llm.status import ai_status

_SCHEMA = {
    "type": "object",
    "properties": {"ok": {"type": "boolean"}},
    "required": ["ok"],
    "additionalProperties": False,
}

_HINTS = {
    "auth": "Anthropic rejected the key. Check it was copied completely and has not been revoked.",
    "connection": "Could not reach Anthropic. Check your internet connection or proxy.",
    "timeout": "The request timed out. Try again.",
    "rate_limited": "Rate limited (the key works, but is being throttled). Try again shortly.",
    "api_error": "Anthropic returned an error. If it says the model is unknown, check ANTHROPIC_MODEL.",
}


async def live_check() -> int:
    settings = get_settings()
    if settings.anthropic_api_key is None:  # main() checks first; this keeps the type honest
        return 1
    client = AnthropicLLMClient(
        api_key=settings.anthropic_api_key.get_secret_value(),
        model=settings.anthropic_model,
        effort=settings.anthropic_effort,
        timeout=settings.ai_request_timeout_seconds,
    )
    try:
        result = await client.generate_json(
            system=[SystemBlock('Reply with the JSON object {"ok": true}.')],
            messages=[ChatMessage("user", "ping")],
            schema=_SCHEMA,
            max_tokens=512,
        )
    except LLMError as exc:
        hint = _HINTS.get(exc.kind, str(exc))
        # For api_error the generic hint can be wrong (it guesses "unknown model"); Anthropic's own
        # message - now carried on the exception - says what actually happened (e.g. a billing
        # problem), so show both rather than let the guess stand alone.
        detail = f" Anthropic said: {exc}" if exc.kind == "api_error" else ""
        print(f"LIVE CHECK FAILED ({exc.kind}): {hint}{detail}")
        return 1
    print(
        f"LIVE CHECK OK: model={result.model} latency={result.latency_ms}ms "
        f"tokens={result.input_tokens}+{result.output_tokens} request_id={result.request_id}"
    )
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("--live", action="store_true", help="send one tiny real request to Claude")
    args = parser.parse_args()

    settings = get_settings()
    status = ai_status(settings)
    print(f"model: {status.model}")
    print(f"key:   {'present' if status.configured else 'MISSING'}")
    for problem in status.problems:
        print(f"PROBLEM: {problem}")
    for warning in status.warnings:
        print(f"WARNING: {warning}")
    if not status.usable:
        return 1
    if args.live:
        return asyncio.run(live_check())
    print("Configuration looks fine. Run with --live to confirm Anthropic accepts the key.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
