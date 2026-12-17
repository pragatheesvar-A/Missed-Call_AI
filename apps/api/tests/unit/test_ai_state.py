from datetime import date, timedelta

import pytest

from app.db.models import Customer, Lead
from app.services.ai.schemas import LeadInfo
from app.services.ai.state import apply_lead_info, known_fields, missing_fields, resolve_status

TODAY = date(2026, 9, 20)


def make_lead(**fields: object) -> Lead:
    base: dict[str, object] = {"status": "contacted", "qualification_status": "pending"}
    base.update(fields)
    return Lead(**base)


def make_customer(name: str | None = None) -> Customer:
    return Customer(phone="+15550100123", name=name)


def test_everything_is_missing_on_a_fresh_lead() -> None:
    assert missing_fields(make_lead()) == [
        "customer_name",
        "service_requested",
        "location",
        "preferred_date",
        "preferred_time",
    ]


def test_missing_shrinks_as_details_arrive_and_keeps_order() -> None:
    lead = make_lead(customer_name="Priya", location="Indiranagar")
    assert missing_fields(lead) == ["service_requested", "preferred_date", "preferred_time"]
    lead.service_type = "AC repair"
    lead.preferred_date = TODAY + timedelta(days=1)
    lead.preferred_time = "morning"
    assert missing_fields(lead) == []
    assert known_fields(lead)["preferred_date"] == "2026-09-21"


def test_blank_strings_count_as_missing() -> None:
    assert "customer_name" in missing_fields(make_lead(customer_name=""))


def test_merge_only_overwrites_with_new_values() -> None:
    lead = make_lead(customer_name="Priya", location="Indiranagar")
    result = apply_lead_info(
        lead, make_customer(), LeadInfo(service_requested="AC not cooling"), today=TODAY
    )
    assert (
        lead.customer_name == "Priya" and lead.location == "Indiranagar"
    )  # untouched (null = no change)
    assert lead.service_type == "AC not cooling"
    assert result.changed["service_requested"] == "AC not cooling"


def test_customer_changing_their_mind_overwrites() -> None:
    lead = make_lead(preferred_date=TODAY + timedelta(days=1), preferred_time="morning")
    friday = TODAY + timedelta(days=5)
    apply_lead_info(
        lead,
        make_customer(),
        LeadInfo(preferred_date=friday, preferred_time="afternoon"),
        today=TODAY,
    )
    assert lead.preferred_date == friday and lead.preferred_time == "afternoon"


def test_past_dates_are_ignored_not_stored() -> None:
    lead = make_lead()
    result = apply_lead_info(
        lead, make_customer(), LeadInfo(preferred_date=TODAY - timedelta(days=1)), today=TODAY
    )
    assert lead.preferred_date is None
    assert result.ignored == {"preferred_date": "in_the_past"}


def test_today_is_allowed_and_far_future_is_not() -> None:
    lead = make_lead()
    apply_lead_info(lead, make_customer(), LeadInfo(preferred_date=TODAY), today=TODAY)
    assert lead.preferred_date == TODAY
    result = apply_lead_info(
        lead, make_customer(), LeadInfo(preferred_date=TODAY + timedelta(days=800)), today=TODAY
    )
    assert lead.preferred_date == TODAY and result.ignored["preferred_date"] == "too_far_ahead"


def test_customer_record_gets_a_name_only_if_it_had_none() -> None:
    customer = make_customer()
    apply_lead_info(make_lead(), customer, LeadInfo(customer_name="Priya"), today=TODAY)
    assert customer.name == "Priya"
    apply_lead_info(make_lead(), customer, LeadInfo(customer_name="Someone Else"), today=TODAY)
    assert customer.name == "Priya"


def test_emergency_urgency_is_sticky() -> None:
    lead = make_lead(urgency="emergency")
    apply_lead_info(lead, make_customer(), LeadInfo(urgency="low"), today=TODAY)
    assert lead.urgency == "emergency"


def test_urgency_can_rise_and_fall_below_emergency() -> None:
    lead = make_lead(urgency="normal")
    apply_lead_info(lead, make_customer(), LeadInfo(urgency="high"), today=TODAY)
    assert lead.urgency == "high"
    apply_lead_info(lead, make_customer(), LeadInfo(urgency="low"), today=TODAY)
    assert lead.urgency == "low"


def test_force_urgency_wins() -> None:
    lead = make_lead()
    apply_lead_info(
        lead, make_customer(), LeadInfo(urgency="normal"), today=TODAY, force_urgency="emergency"
    )
    assert lead.urgency == "emergency"


@pytest.mark.parametrize(
    ("current", "proposed", "expected"),
    [
        ("new", "engaged", "engaged"),
        ("contacted", "engaged", "engaged"),
        ("engaged", "engaged", "engaged"),
        ("qualified", "engaged", "qualified"),  # never backwards
        ("booked", "engaged", "booked"),  # the assistant can never un-book
        ("engaged", "lost", "lost"),
        ("booked", "lost", "lost"),
        ("lost", "engaged", "lost"),  # closed stays closed
        ("completed", "engaged", "completed"),
        ("spam", "engaged", "spam"),
    ],
)
def test_status_transitions(current: str, proposed: str, expected: str) -> None:
    assert resolve_status(current, proposed) == expected


def test_the_assistant_cannot_qualify_or_book_a_lead() -> None:
    for status in ("qualified", "booked"):
        with pytest.raises(ValueError):
            LeadInfo(lead_status=status)  # type: ignore[arg-type]


def test_intent_is_merged_and_unclear_never_erases_it() -> None:
    lead = make_lead()
    apply_lead_info(lead, make_customer(), LeadInfo(customer_intent="ask_price"), today=TODAY)
    assert lead.customer_intent == "ask_price"
    apply_lead_info(lead, make_customer(), LeadInfo(customer_intent="unclear"), today=TODAY)
    assert lead.customer_intent == "ask_price"
    apply_lead_info(lead, make_customer(), LeadInfo(customer_intent="book_visit"), today=TODAY)
    assert lead.customer_intent == "book_visit"


def test_merge_no_longer_promotes_to_qualified() -> None:
    lead = make_lead(
        status="engaged",
        customer_name="A",
        service_type="AC",
        location="X",
        preferred_date=TODAY + timedelta(days=1),
        preferred_time="10am",
    )
    apply_lead_info(lead, make_customer(), LeadInfo(), today=TODAY)
    assert lead.status == "engaged"  # qualification is decided by services/qualification.py
