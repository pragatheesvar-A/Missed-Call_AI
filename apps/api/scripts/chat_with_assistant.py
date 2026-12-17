"""Chat with the AI assistant from the terminal, playing the customer. Uses REAL Claude.

    python -m scripts.chat_with_assistant --business-id <uuid>
    python -m scripts.chat_with_assistant --business-id <uuid> --phone +15550100777

Needs ANTHROPIC_API_KEY (environment or apps/api/.env) and the database from DATABASE_URL.
Each run simulates a missed call (creating a lead + the opening greeting), then you type as the
customer. After every reply the structured state the backend extracted is printed.
Commands: /state  show the lead   /quit  exit
"""

import argparse
import asyncio
import secrets
import sys
import uuid
from datetime import UTC, datetime

from app.core.config import get_settings
from app.db.session import get_engine, get_sessionmaker
from app.integrations.llm.factory import get_llm_client
from app.schemas.webhooks import MissedCallWebhook
from app.services.ai.engine import TurnResult, handle_customer_message
from app.services.missed_calls import process_missed_call


def show(result: TurnResult) -> None:
    lead = result.lead
    print(
        f"\n  assistant ({result.handled_by}): {result.assistant_message.body if result.assistant_message else '(no reply)'}"
    )
    print("  -- structured state (what the backend stored) --")
    print(
        f"  name={lead.customer_name!r} service={lead.service_type!r} location={lead.location!r} "
        f"date={lead.preferred_date} time={lead.preferred_time!r}"
    )
    print(
        f"  urgency={lead.urgency} status={lead.status} missing={result.missing} "
        f"needs_human={result.needs_human} reason={result.handoff_reason}"
    )
    if result.violations:
        print(f"  guardrail rejected earlier draft(s): {result.violations}")
    print()


async def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("--business-id", required=True)
    parser.add_argument("--phone", default=f"+1555010{secrets.randbelow(10_000):04d}")
    args = parser.parse_args()

    settings = get_settings()
    if settings.anthropic_api_key is None:
        print(
            "ANTHROPIC_API_KEY is not set (put it in apps/api/.env). Nothing was sent.",
            file=sys.stderr,
        )
        return 2
    llm = get_llm_client()
    business_id = uuid.UUID(args.business_id)
    maker = get_sessionmaker()

    async with maker() as session:
        started = await process_missed_call(
            session,
            MissedCallWebhook(
                call_id=f"cli_{uuid.uuid4().hex[:12]}",
                business_id=business_id,
                caller_phone=args.phone,
                call_status="missed",
                timestamp=datetime.now(UTC),
                duration=0,
            ),
        )
    if started.conversation_id is None:
        print("The missed call did not open a conversation (was it a duplicate?).")
        return 1
    conversation_id = started.conversation_id
    print(f"Model: {settings.anthropic_model}   conversation: {conversation_id}")
    print(
        "Missed call received. The assistant opens with its template greeting (see the dashboard)."
    )
    print("Type as the customer. /quit to stop.\n")

    while True:
        try:
            text = input("customer> ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if text in ("/quit", "/exit"):
            break
        if not text:
            continue
        async with maker() as session:
            try:
                result = await handle_customer_message(
                    session,
                    llm,
                    settings,
                    business_id=business_id,
                    conversation_id=conversation_id,
                    text=text,
                )
            except Exception as exc:  # show the error, keep the session alive
                print(f"  error: {type(exc).__name__}: {exc}")
                continue
        show(result)
    await get_engine().dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
