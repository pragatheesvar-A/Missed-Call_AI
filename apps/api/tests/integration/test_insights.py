"""Revenue recovered, the missed-call heatmap and the do-this-now list, through the real API and database."""
# ruff: noqa: F811  (a pytest fixture imported from another module is "redefined" by test parameters)

import json
import uuid
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import text

from app.db.models import Call
from tests.integration.test_e2e_workflows import (  # noqa: F401  (shop is a fixture)
    API,
    Shop,
    shop,
)

IST = ZoneInfo("Asia/Kolkata")


async def open_lead(shop: Shop, phone: str) -> tuple[uuid.UUID, uuid.UUID]:
    """A missed call from ``phone``: returns (lead_id, conversation_id)."""
    await shop.env.open(phone)
    assert shop.env.lead_id and shop.env.conversation_id
    return shop.env.lead_id, shop.env.conversation_id


async def sql(shop: Shop, statement: str, **params: object) -> None:
    async with shop.env.maker() as s:
        await s.execute(text(statement), params)
        await s.commit()


def phone(n: int) -> str:
    return f"+9198765432{n:02d}"


# ===================================================================== revenue recovered


async def test_revenue_shows_no_rupees_until_a_job_value_is_set(shop: Shop) -> None:
    lead, _ = await open_lead(shop, phone(1))
    await sql(shop, "update leads set status = 'booked' where id = :i", i=lead)
    data = await shop.get("/insights/revenue")
    assert data["missed_call_leads"] == 1 and data["booked"] == 1
    assert data["average_job_value_paise"] is None
    assert data["estimated_paise"] is None and data["confirmed_paise"] is None  # nothing invented


async def test_revenue_counts_booked_and_completed_missed_call_leads_in_the_period(
    shop: Shop, make_user, onboard
) -> None:
    ids = [(await open_lead(shop, phone(n)))[0] for n in range(1, 7)]
    await sql(shop, "update leads set status = 'booked' where id = :i", i=ids[0])
    await sql(shop, "update leads set status = 'completed' where id = :i", i=ids[1])
    await sql(shop, "update leads set status = 'completed' where id = :i", i=ids[2])
    await sql(shop, "update leads set status = 'lost' where id = :i", i=ids[3])
    await sql(  # not from a missed call: not what this product recovered
        shop,
        "update leads set status = 'completed', source = 'manual' where id = :i",
        i=ids[4],
    )
    await sql(  # completed, but 40 days ago: outside the 30-day window
        shop,
        "update leads set status = 'completed', created_at = now() - interval '40 days' where id = :i",
        i=ids[5],
    )
    r = await shop.client.patch(
        f"{API}/settings", json={"average_job_value_paise": 350_000}, headers=shop.h
    )
    assert r.status_code == 200 and r.json()["average_job_value_paise"] == 350_000

    data = await shop.get("/insights/revenue")
    assert (data["missed_call_leads"], data["booked"], data["completed"]) == (4, 1, 2)
    assert data["estimated_paise"] == 3 * 350_000  # booked + completed
    assert data["confirmed_paise"] == 2 * 350_000  # completed only
    assert (await shop.get("/insights/revenue", days=90))["completed"] == 3  # the wider window

    rival = await make_user("rival")
    await onboard(rival, "Rival AC")
    theirs = (await shop.client.get(f"{API}/insights/revenue", headers=rival.headers)).json()
    assert theirs["missed_call_leads"] == 0 and theirs["average_job_value_paise"] is None


async def test_the_job_value_is_validated_and_can_be_cleared(shop: Shop) -> None:
    for bad in (-1, 100_000_001, "lots", 12.5):
        r = await shop.client.patch(
            f"{API}/settings", json={"average_job_value_paise": bad}, headers=shop.h
        )
        assert r.status_code == 422, bad
    ok = await shop.client.patch(
        f"{API}/settings", json={"average_job_value_paise": 100_000_000}, headers=shop.h
    )
    assert ok.status_code == 200
    cleared = await shop.client.patch(
        f"{API}/settings", json={"average_job_value_paise": None}, headers=shop.h
    )
    assert cleared.json()["average_job_value_paise"] is None
    assert (await shop.get("/settings"))["average_job_value_paise"] is None


async def test_insights_reject_bad_periods_and_anonymous_callers(shop: Shop) -> None:
    for path in ("revenue", "missed-hours"):
        for days in (0, 366):
            r = await shop.client.get(
                f"{API}/insights/{path}", params={"days": days}, headers=shop.h
            )
            assert r.status_code == 422, (path, days)
    for path in ("revenue", "missed-hours", "actions"):
        assert (await shop.client.get(f"{API}/insights/{path}")).status_code == 401


# ======================================================================== missed-call hours


def last_weekday(weekday: int, hour: int, minute: int = 0, weeks_back: int = 0) -> datetime:
    """The most recent given weekday (0 = Monday) in India at hour:minute, as a UTC time."""
    now = datetime.now(IST)
    day = now - timedelta(days=(now.weekday() - weekday) % 7 or 7) - timedelta(weeks=weeks_back)
    return day.replace(hour=hour, minute=minute, second=0, microsecond=0).astimezone(UTC)


async def test_the_heatmap_buckets_missed_calls_in_the_business_time_zone(shop: Shop) -> None:
    # Saturday is closed; Monday-Friday 09:00-19:00 (the fixture opens every day, so close Saturday)
    hours = {d: [{"start": "09:00", "end": "19:00"}] for d in ("mon", "tue", "wed", "thu", "fri")}
    await sql(
        shop,
        "update business_settings set working_hours = cast(:h as jsonb) where business_id = :b",
        h=json.dumps(hours),
        b=shop.env.business_id,
    )
    moments = [
        last_weekday(5, 10, 15),
        last_weekday(5, 10, 45, weeks_back=1),
        last_weekday(5, 11, 5),
        last_weekday(5, 10, 5, weeks_back=2),
        last_weekday(1, 14, 0),  # Tuesday afternoon, open
        last_weekday(6, 7, 30),  # Sunday morning, closed
    ]
    for n, moment in enumerate(moments):
        lead, _ = await open_lead(shop, phone(n + 1))
        await sql(shop, "update leads set missed_call_at = :t where id = :i", t=moment, i=lead)

    data = await shop.get("/insights/missed-hours")
    assert data["timezone"] == "Asia/Kolkata" and data["total"] == 6
    grid = data["grid"]
    assert len(grid) == 7 and all(len(row) == 24 for row in grid)
    assert (grid[5][10], grid[5][11], grid[1][14], grid[6][7]) == (3, 1, 1, 1)  # IST, not UTC
    assert sum(map(sum, grid)) == 6
    assert data["outside_hours"] == 5  # 4 Saturday + 1 Sunday
    assert data["busiest"] == {"weekday": 5, "day": "Saturday", "start_hour": 10, "count": 4}
    assert (
        "Saturday 10:00-12:00" in data["suggestion"] and "You are closed then" in data["suggestion"]
    )
    assert "Over half" in data["suggestion"]


async def test_a_call_is_counted_once_even_with_a_call_record_and_a_lead(shop: Shop) -> None:
    when = last_weekday(2, 12, 0)
    lead, _ = await open_lead(shop, phone(1))
    await sql(shop, "update leads set missed_call_at = :t where id = :i", t=when, i=lead)
    async with shop.env.maker() as s:
        s.add(
            Call(
                business_id=shop.env.business_id,
                provider="exotel",
                provider_call_id="c-1",
                is_missed=True,
                status="missed",
                lead_id=lead,
                first_event_at=when,
                last_event_at=when,
            )
        )
        s.add(  # a missed call with no lead yet (provider record only) still counts
            Call(
                business_id=shop.env.business_id,
                provider="exotel",
                provider_call_id="c-2",
                is_missed=True,
                status="missed",
                first_event_at=when,
                last_event_at=when,
            )
        )
        s.add(  # an answered call is not a missed call
            Call(
                business_id=shop.env.business_id,
                provider="exotel",
                provider_call_id="c-3",
                is_missed=False,
                status="completed",
                first_event_at=when,
                last_event_at=when,
            )
        )
        await s.commit()
    data = await shop.get("/insights/missed-hours")
    assert data["total"] == 2 and data["grid"][2][12] == 2


async def test_the_heatmap_gives_no_advice_from_a_handful_of_calls(shop: Shop) -> None:
    empty = await shop.get("/insights/missed-hours")
    assert empty["total"] == 0 and empty["busiest"] is None and empty["suggestion"] is None
    lead, _ = await open_lead(shop, phone(1))
    await sql(
        shop, "update leads set missed_call_at = :t where id = :i", t=last_weekday(3, 9), i=lead
    )
    few = await shop.get("/insights/missed-hours")
    assert few["total"] == 1 and few["busiest"] is not None and few["suggestion"] is None


async def test_without_working_hours_nothing_is_claimed_about_being_closed(shop: Shop) -> None:
    await sql(
        shop,
        "update business_settings set working_hours = '{}'::jsonb where business_id = :b",
        b=shop.env.business_id,
    )
    for n in range(6):
        lead, _ = await open_lead(shop, phone(n + 1))
        await sql(
            shop,
            "update leads set missed_call_at = :t where id = :i",
            t=last_weekday(4, 20, n),
            i=lead,
        )
    data = await shop.get("/insights/missed-hours")
    assert data["outside_hours"] is None
    assert data["suggestion"] and "closed" not in data["suggestion"]


# =========================================================================== do this now


async def test_an_account_with_nothing_to_do_gets_an_empty_list(shop: Shop) -> None:
    assert await shop.get("/insights/actions") == {"total": 0, "items": []}


async def test_the_list_is_ranked_deduplicated_and_links_to_where_to_act(
    shop: Shop, make_user, onboard
) -> None:
    urgent, urgent_conv = await open_lead(shop, phone(1))
    waiting, waiting_conv = await open_lead(shop, phone(2))
    approve, approve_conv = await open_lead(shop, phone(3))
    qualified, _ = await open_lead(shop, phone(4))
    quiet, quiet_conv = await open_lead(shop, phone(5))
    both, both_conv = await open_lead(shop, phone(6))  # urgent AND waiting: one task
    fresh, _ = await open_lead(shop, phone(7))  # just contacted: nothing to do yet
    closed, closed_conv = await open_lead(shop, phone(8))  # a closed lead is never listed

    await sql(
        shop,
        "update leads set qualification_state = 'URGENT', customer_name = 'Urgent Uma' where id = :i",
        i=urgent,
    )
    await sql(
        shop,
        "update conversations set needs_human = true, handoff_at = now() - interval '2 hours' where id = :i",
        i=waiting_conv,
    )
    await sql(shop, "update leads set customer_name = 'Waiting Wasim' where id = :i", i=waiting)
    await sql(shop, "update leads set qualification_state = 'URGENT' where id = :i", i=both)
    await sql(shop, "update conversations set needs_human = true where id = :i", i=both_conv)
    await sql(shop, "update leads set customer_name = 'Approve Anil' where id = :i", i=approve)
    await sql(
        shop,
        "insert into appointments (business_id, lead_id, customer_id, starts_at, ends_at, status, timezone) "
        "select business_id, id, customer_id, now() + interval '2 days', now() + interval '2 days 1 hour', "
        "'requested', 'Asia/Kolkata' from leads where id = :i",
        i=approve,
    )
    await sql(
        shop,
        "update leads set status = 'qualified', qualified_at = now() - interval '3 hours', customer_name = 'Qualified Qadir' where id = :i",
        i=qualified,
    )
    await sql(
        shop,
        "update conversations set last_outbound_at = now() - interval '30 hours', last_inbound_at = null where id = :i",
        i=quiet_conv,
    )
    await sql(shop, "update leads set customer_name = 'Quiet Quinn' where id = :i", i=quiet)
    await sql(
        shop,
        "update leads set status = 'lost', qualification_state = 'URGENT' where id = :i",
        i=closed,
    )
    await sql(shop, "update conversations set needs_human = true where id = :i", i=closed_conv)

    data = await shop.get("/insights/actions")
    kinds = [(i["kind"], i["lead_id"]) for i in data["items"]]
    assert data["total"] == 6 and len(data["items"]) == 6
    assert [k for k, _ in kinds] == [
        "urgent",
        "urgent",  # the customer who was urgent AND waiting appears once, as urgent
        "needs_person",
        "approve_booking",
        "qualified_waiting",
        "gone_quiet",
    ]
    assert str(both) in {lid for _, lid in kinds} and len({lid for _, lid in kinds}) == 6
    assert str(closed) not in {lid for _, lid in kinds} and str(fresh) not in {
        lid for _, lid in kinds
    }

    by_kind = {i["kind"]: i for i in data["items"] if i["kind"] != "urgent"}
    assert "Waiting Wasim is waiting for a person" == by_kind["needs_person"]["title"]
    assert "Waiting 2 h." == by_kind["needs_person"]["detail"]
    assert by_kind["needs_person"]["conversation_id"] == str(waiting_conv)
    assert (
        by_kind["approve_booking"]["appointment_id"]
        and "Approve Anil" in by_kind["approve_booking"]["title"]
    )
    assert "Requested for" in by_kind["approve_booking"]["detail"]
    assert "Qualified Qadir is qualified but not booked" == by_kind["qualified_waiting"]["title"]
    assert "No answer for 30 h" in by_kind["gone_quiet"]["detail"]

    rival = await make_user("rival")
    await onboard(rival, "Rival AC")
    theirs = (await shop.client.get(f"{API}/insights/actions", headers=rival.headers)).json()
    assert theirs == {"total": 0, "items": []}


async def test_a_qualified_lead_with_a_live_appointment_or_a_reply_is_not_listed(
    shop: Shop,
) -> None:
    booked, _ = await open_lead(shop, phone(1))
    await sql(
        shop,
        "update leads set status = 'qualified', qualified_at = now() - interval '5 hours' where id = :i",
        i=booked,
    )
    await sql(
        shop,
        "insert into appointments (business_id, lead_id, customer_id, starts_at, ends_at, status, timezone) "
        "select business_id, id, customer_id, now() + interval '1 day', now() + interval '1 day 1 hour', "
        "'confirmed', 'Asia/Kolkata' from leads where id = :i",
        i=booked,
    )
    replied, conv = await open_lead(shop, phone(2))
    await sql(
        shop,
        "update conversations set last_outbound_at = now() - interval '30 hours', last_inbound_at = now() - interval '1 hour' where id = :i",
        i=conv,
    )
    assert await shop.get("/insights/actions") == {"total": 0, "items": []}
    assert replied  # (the lead exists; the customer answered, so it is not "gone quiet")


async def test_only_the_top_items_are_returned_but_the_total_is_honest(shop: Shop) -> None:
    for n in range(10):
        lead, _ = await open_lead(shop, phone(n + 1))
        await sql(shop, "update leads set qualification_state = 'URGENT' where id = :i", i=lead)
    data = await shop.get("/insights/actions")
    assert data["total"] == 10 and len(data["items"]) == 8


# ============================================================================= lead priority


async def test_leads_carry_a_derived_priority_and_the_dashboard_counts_the_open_ones(
    shop: Shop, make_user, onboard
) -> None:
    hot, _ = await open_lead(shop, phone(1))
    warm, _ = await open_lead(shop, phone(2))
    cold, _ = await open_lead(shop, phone(3))
    done, _ = await open_lead(shop, phone(4))
    await sql(
        shop,
        "update leads set urgency = 'emergency', qualification_state = 'URGENT' where id = :i",
        i=hot,
    )
    await sql(
        shop,
        "update leads set qualification_score = 55, qualification_state = 'CONTACTED' where id = :i",
        i=warm,
    )
    await sql(shop, "update leads set qualification_score = 10 where id = :i", i=cold)
    await sql(
        shop, "update leads set status = 'completed', urgency = 'emergency' where id = :i", i=done
    )

    items = {i["id"]: i for i in (await shop.get("/leads", limit=50))["items"]}
    assert (
        items[str(hot)]["priority"] == "HOT" and items[str(hot)]["recommended_action"] == "call_now"
    )
    assert "emergency" in items[str(hot)]["priority_reason"]
    assert items[str(warm)]["priority"] == "WARM"
    assert items[str(cold)]["priority"] == "COLD"
    assert items[str(done)]["priority"] is None and items[str(done)]["recommended_action"] is None

    summary = await shop.get("/dashboard/summary")
    assert summary["leads_by_priority"] == {
        "HOT": 1,
        "WARM": 1,
        "COLD": 1,
    }  # the closed lead is not counted

    rival = await make_user("rival")
    await onboard(rival, "Rival AC")
    theirs = (await shop.client.get(f"{API}/dashboard/summary", headers=rival.headers)).json()
    assert theirs["leads_by_priority"] == {"HOT": 0, "WARM": 0, "COLD": 0}


async def test_a_client_cannot_set_a_priority(shop: Shop) -> None:
    lead, _ = await open_lead(shop, phone(1))
    for body in ({"priority": "HOT"}, {"recommended_action": "call_now"}):
        r = await shop.client.patch(f"{API}/leads/{lead}", json=body, headers=shop.h)
        assert r.status_code == 422  # unknown fields are refused: it is derived, never written
