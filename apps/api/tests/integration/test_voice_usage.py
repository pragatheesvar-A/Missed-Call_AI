"""Voice usage tracking (Phase H), on the EXISTING billing/usage system
(app.services.billing.usage.record/used, the UsageCounter table) - the same machinery Metric.LEADS
and Metric.AI_REPLIES already use. No parallel counters, no new table.
"""

import uuid

import pytest

from app.billing.plans import Metric
from app.services.billing import usage
from tests.voice_helpers import Voi, post_voice, voice_event


@pytest.fixture
async def voi(client, engine, make_user, onboard) -> Voi:  # type: ignore[no-untyped-def]
    owner = await make_user("owner")
    business = await onboard(owner, "CoolAir Services")
    ctx = Voi(owner, uuid.UUID(business["id"]), engine)
    await ctx.add_number()
    return ctx


async def _used(voi: Voi, metric: Metric) -> int:  # type: ignore[no-untyped-def]
    async with voi.maker() as session:
        return await usage.used(session, voi.business_id, metric)


# --------------------------------------------------------------------------------- VOICE_CALLS


async def test_voice_calls_increments_once_per_call_not_once_per_event(client, voi) -> None:  # type: ignore[no-untyped-def]
    await post_voice(client, voice_event("vc-usage-1", status="ringing"))
    await post_voice(client, voice_event("vc-usage-1", status="completed", duration=30))
    await post_voice(
        client, voice_event("vc-usage-1", status="completed", duration=30)
    )  # duplicate
    assert await _used(voi, Metric.VOICE_CALLS) == 1


async def test_voice_calls_increments_again_for_a_genuinely_second_call(client, voi) -> None:  # type: ignore[no-untyped-def]
    await post_voice(client, voice_event("vc-usage-2a", status="ringing"))
    await post_voice(client, voice_event("vc-usage-2b", status="ringing"))
    assert await _used(voi, Metric.VOICE_CALLS) == 2


async def test_an_ignored_call_to_an_unregistered_number_is_never_counted(client, voi) -> None:  # type: ignore[no-untyped-def]
    resp = await post_voice(client, voice_event("vc-usage-3", to="+919999999999", status="ringing"))
    assert resp.status_code == 200
    assert await _used(voi, Metric.VOICE_CALLS) == 0


# ------------------------------------------------------------------------------- VOICE_MINUTES


async def test_voice_minutes_records_the_final_duration_once_the_call_ends(client, voi) -> None:  # type: ignore[no-untyped-def]
    await post_voice(client, voice_event("vc-usage-4", status="ringing"))
    await post_voice(client, voice_event("vc-usage-4", status="in_progress", event_type="silence"))
    await post_voice(client, voice_event("vc-usage-4", status="completed", duration=125))
    assert await _used(voi, Metric.VOICE_MINUTES) == 3  # ceil(125 / 60)


async def test_voice_minutes_rounds_a_partial_minute_up(client, voi) -> None:  # type: ignore[no-untyped-def]
    await post_voice(client, voice_event("vc-usage-5", status="ringing"))
    await post_voice(client, voice_event("vc-usage-5", status="completed", duration=61))
    assert await _used(voi, Metric.VOICE_MINUTES) == 2


async def test_voice_minutes_is_never_double_counted_on_a_late_repeated_terminal_event(
    client, voi
) -> None:  # type: ignore[no-untyped-def]
    await post_voice(client, voice_event("vc-usage-6", status="ringing"))
    await post_voice(client, voice_event("vc-usage-6", status="completed", duration=60))
    # A retried/late duplicate delivery of essentially the same terminal event (a different
    # event_id, since a real duplicate would already be caught by the webhook_events ledger).
    await post_voice(
        client,
        voice_event("vc-usage-6", status="completed", duration=60, event_id="vc-usage-6:late"),
    )
    assert await _used(voi, Metric.VOICE_MINUTES) == 1  # never counted twice


async def test_a_zero_duration_call_records_no_minutes(client, voi) -> None:  # type: ignore[no-untyped-def]
    await post_voice(client, voice_event("vc-usage-7", status="ringing"))
    await post_voice(client, voice_event("vc-usage-7", status="no_answer"))  # never connected
    assert await _used(voi, Metric.VOICE_MINUTES) == 0


# ------------------------------------------------------------------------ tenant isolation


async def test_usage_is_counted_only_against_the_business_that_was_actually_called(
    client, voi, make_user, onboard, engine
) -> None:  # type: ignore[no-untyped-def]
    other_owner = await make_user("owner2")
    other_business = await onboard(other_owner, "Second Business")
    other = Voi(other_owner, uuid.UUID(other_business["id"]), engine)
    await other.add_number("+918041230003")

    await post_voice(client, voice_event("vc-usage-8", status="ringing"))  # calls voi's number
    assert await _used(voi, Metric.VOICE_CALLS) == 1
    assert await _used(other, Metric.VOICE_CALLS) == 0
