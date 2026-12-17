"""Customer opt-out from automated WhatsApp messages.

Meta's WhatsApp Business Messaging Policy: "You must respect all requests (either on or off
WhatsApp) by a person to block, discontinue, or otherwise opt out of communications from you via
WhatsApp". A customer who texts one of the keywords below is marked ``opted_out_at``; from then on
nothing is sent to them automatically (the dispatcher refuses, missed-call follow-ups are skipped)
and any message they write is left for a person.

Matching is on the whole message, not a word inside it: "please stop the AC leak" is a service
request, not an opt-out. Deliberately not keywords: "cancel", "end", "quit" (a customer may want to
cancel an appointment).
"""

import re
from datetime import datetime

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Conversation, Customer, Message

_PUNCT = re.compile(r"[^\w\s]", re.UNICODE)
_OPT_OUT = frozenset(
    {
        "stop",
        "stop all",
        "stopall",
        "unsubscribe",
        "opt out",
        "optout",
        "stop messages",
        "stop messaging",
        "stop messaging me",
        "do not message me",
        "dont message me",
    }
)
_OPT_IN = frozenset({"start", "unstop", "subscribe", "opt in", "optin", "resume"})


def _normalise(text: str) -> str:
    return " ".join(_PUNCT.sub(" ", text.lower()).split())


def is_opt_out_request(text: str) -> bool:
    return _normalise(text) in _OPT_OUT


def is_opt_in_request(text: str) -> bool:
    return _normalise(text) in _OPT_IN


async def apply_opt_out(session: AsyncSession, customer: Customer, *, at: datetime) -> int:
    """Mark the customer opted out and cancel anything still waiting to be sent to them.
    Returns the number of queued messages cancelled. The caller commits."""
    customer.opted_out_at = at
    conversation_ids = select(Conversation.id).where(Conversation.customer_id == customer.id)
    result = await session.execute(
        update(Message)
        .where(
            Message.conversation_id.in_(conversation_ids),
            Message.direction == "outbound",
            Message.status == "queued",
        )
        .values(
            status="failed",
            failed_at=at,
            next_attempt_at=None,
            error_code="opted_out",
            error_message="The customer opted out of messages",
        )
    )
    return int(getattr(result, "rowcount", 0) or 0)
