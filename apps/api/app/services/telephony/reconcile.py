"""Learn the outcome of calls whose callback did not carry one.

Exotel's Passthru applet reports who called and which number was dialled (``CallSid``, ``CallFrom``,
``CallTo``, ``Direction``), not whether the business answered. Exotel's Call Details API does report the
final ``Status`` of a call (queued, ringing, in-progress, completed, failed, busy, no-answer). So a call
recorded with an unknown outcome is looked up a minute or so after it started, and the answer goes through
exactly the same business logic as a callback would (``handle_call_event``): the same idempotency, the same
lead creation, the same follow-up gate.

Safe by construction:
  * the event id is the one a callback with that status would have, so a status that already arrived as a
    callback is recognised as a duplicate;
  * only documented final statuses can make a call "missed" (no-answer, busy); anything else, and anything
    the API does not confirm, changes nothing;
  * numbers are matched to a registered, active business number like any callback, so a From/To reading we
    misunderstood ends as "unknown number", never as a lead for the wrong business;
  * each call is polled at most about once a minute and only for ``max_age`` (30 minutes), and the loop stops
    at the first sign the provider is unavailable (its own retry logic is not fought).

Off unless ``EXOTEL_RECONCILE_CALLS`` is set: how Exotel reports a call nobody answered on an incoming flow is
not stated in its documentation, so check it on a test call first (docs/TELEPHONY_PRODUCTION.md).
"""

import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.db.models import Call
from app.integrations.telephony.base import CallStatus, VerificationError
from app.integrations.telephony.exotel import ExotelProvider
from app.services.telephony.call_events import handle_call_event

logger = logging.getLogger(__name__)

OPEN_STATUSES = (CallStatus.UNKNOWN.value, CallStatus.RINGING.value, CallStatus.ANSWERED.value)


async def reconcile_calls(
    maker: async_sessionmaker[AsyncSession],
    settings: Settings,
    adapter: ExotelProvider,
    *,
    now: datetime | None = None,
    limit: int = 20,
) -> dict[str, int]:
    """Look up calls that are old enough to have finished but have no final status. Returns counts."""
    now = now or datetime.now(UTC)
    counts = {"checked": 0, "applied": 0, "unavailable": 0, "not_found": 0}
    oldest = now - timedelta(seconds=settings.exotel_reconcile_max_age_seconds)
    youngest = now - timedelta(seconds=settings.exotel_reconcile_min_age_seconds)
    async with maker() as session:
        due = (
            await session.execute(
                select(Call.id, Call.provider_call_id)
                .where(
                    Call.provider == "exotel",
                    Call.status.in_(OPEN_STATUSES),
                    Call.direction.in_(("inbound", "unknown")),
                    Call.created_at > oldest,
                    Call.created_at < youngest,
                    Call.last_event_at < youngest,  # not polled (or updated) in the last minute
                )
                .order_by(Call.created_at)
                .limit(limit)
            )
        ).all()
    for call_id, sid in due:
        counts["checked"] += 1
        try:
            event = await adapter.fetch_event(sid)
        except VerificationError as exc:
            logger.warning(
                "call_reconcile_lookup_failed",
                extra={"reason": exc.reason, "transient": exc.transient},
            )
            if exc.transient:
                counts["unavailable"] += 1
                break  # Exotel (or our credentials) is not answering: try again next round
            counts["not_found"] += 1
            await _touch(maker, call_id, now)
            continue
        if event.direction == "outbound":
            # Exotel calls this an outbound call although the callback said incoming: contradictory, so
            # it is never a missed call. Leave it as recorded.
            logger.warning("call_reconcile_direction_conflict")
            await _touch(maker, call_id, now)
            continue
        async with maker() as session:
            outcome = await handle_call_event(session, event, settings)
        if outcome.status == "processed" and outcome.reason not in ("status_not_newer",):
            counts["applied"] += 1
        await _touch(maker, call_id, now)  # poll again in a minute only if it is still open
    if counts["checked"]:
        logger.info("call_reconcile_round", extra=counts)
    return counts


async def _touch(maker: async_sessionmaker[AsyncSession], call_id: object, now: datetime) -> None:
    async with maker() as session:
        await session.execute(update(Call).where(Call.id == call_id).values(last_event_at=now))
        await session.commit()
