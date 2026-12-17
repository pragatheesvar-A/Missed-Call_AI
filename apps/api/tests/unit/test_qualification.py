"""The deterministic qualification rules: pure functions, no database, no AI."""

import dataclasses
from datetime import date

import pytest

from app.services.qualification import (
    QUALIFIED_MIN_SCORE,
    WEIGHTS,
    QualificationInput,
    area_matches,
    describe_rules,
    evaluate,
    service_matches,
)

TOMORROW = date(2026, 9, 21)


def make(**over: object) -> QualificationInput:
    """A brand-new missed-call lead with a valid phone and nothing else."""
    base: dict[str, object] = {
        "phone": "+15550100123",
        "opted_out": False,
        "customer_name": None,
        "service": None,
        "location": None,
        "preferred_date": None,
        "preferred_time": None,
        "urgency": "normal",
        "intent": None,
        "status": "new",
        "needs_human": False,
        "handoff_reason": None,
        "customer_replied": False,
        "industry": "ac_service",
        "configured_services": (),
        "service_area": None,
    }
    base.update(over)
    return QualificationInput(**base)  # type: ignore[arg-type]


def complete(**over: object) -> QualificationInput:
    """A customer who has given every detail (any field can be overridden)."""
    fields: dict[str, object] = {
        "customer_name": "Priya",
        "service": "AC not cooling",
        "location": "Indiranagar, Bengaluru",
        "preferred_date": TOMORROW,
        "preferred_time": "morning",
        "status": "engaged",
        "customer_replied": True,
    }
    fields.update(over)
    return make(**fields)


def reason(result, code: str):  # type: ignore[no-untyped-def]
    return next(r for r in result.reasons if r.code == code)


# ------------------------------------------------------------------ the scoring table


def test_weights_sum_to_100() -> None:
    assert sum(WEIGHTS.values()) == 100


def test_a_fully_specified_request_scores_100_when_nothing_is_excluded() -> None:
    result = evaluate(complete(intent="book_visit", urgency="high", service_area="Bengaluru"))
    assert result.score == 100


def test_a_bare_missed_call_scores_only_what_is_actually_known() -> None:
    result = evaluate(make())
    # phone valid (10) earned; applicable = all but the (unconfigured-area) factor = 90
    assert result.score == round(100 * 10 / 90)
    assert reason(result, "phone_valid").points == 10
    assert reason(result, "customer_name").points == 0


@pytest.mark.parametrize(
    ("field", "value", "code", "points"),
    [
        ("customer_name", "Ravi", "customer_name", 5),
        ("service", "AC repair", "service_identified", 15),
        ("location", "HSR Layout", "location_provided", 10),
        ("preferred_date", TOMORROW, "preferred_date", 10),
        ("preferred_time", "4pm", "preferred_time", 10),
        ("customer_replied", True, "customer_replied", 5),
        ("urgency", "high", "urgency", 5),
        ("urgency", "emergency", "urgency", 5),
    ],
)
def test_each_factor_earns_exactly_its_weight(
    field: str, value: object, code: str, points: int
) -> None:
    result = evaluate(make(**{field: value}))
    assert reason(result, code).points == points and reason(result, code).max == points


@pytest.mark.parametrize(
    ("intent", "points"),
    [
        ("book_visit", 15),
        ("ask_price", 8),
        ("ask_info", 5),
        ("complaint", 0),
        ("other", 0),
        ("unclear", 0),
        (None, 0),
    ],
)
def test_intent_points_table(intent: str | None, points: int) -> None:
    assert reason(evaluate(make(intent=intent)), "customer_intent").points == points


def test_normal_or_low_urgency_earns_no_urgency_points() -> None:
    for level in ("normal", "low", None):
        assert reason(evaluate(make(urgency=level)), "urgency").points == 0


def test_score_is_always_between_0_and_100_and_an_integer() -> None:
    for data in (
        make(),
        complete(),
        complete(intent="book_visit", urgency="emergency"),
        make(phone="bad"),
    ):
        assert isinstance(evaluate(data).score, int) and 0 <= evaluate(data).score <= 100


def test_evaluation_is_deterministic() -> None:
    data = complete(intent="ask_price", service_area="Bengaluru")
    first, second = evaluate(data), evaluate(data)
    assert first == second and first.reasons_json() == second.reasons_json()


def test_adding_information_never_lowers_the_score() -> None:
    data = make()
    score = evaluate(data).score
    for change in (
        {"customer_name": "Priya"},
        {"service": "AC repair"},
        {"location": "Indiranagar"},
        {"preferred_date": TOMORROW},
        {"preferred_time": "morning"},
        {"customer_replied": True},
        {"intent": "book_visit"},
        {"urgency": "high"},
    ):
        data = dataclasses.replace(data, **change)
        new = evaluate(data).score
        assert new >= score, change
        score = new


def test_factors_that_cannot_apply_are_excluded_not_counted_as_failures() -> None:
    without_area = evaluate(complete())
    assert reason(without_area, "service_area_match").kind == "not_applicable"
    # an owner who never set a service area is not penalised for it
    assert without_area.score == round(100 * (10 + 5 + 15 + 5 + 10 + 10 + 10 + 5) / 90)
    matched = evaluate(complete(service_area="Bengaluru"))
    assert reason(matched, "service_area_match").points == 10 and matched.score > without_area.score


# ------------------------------------------------------------------ service / area matching


@pytest.mark.parametrize(
    ("service", "expected"),
    [
        ("AC not cooling", True),
        ("air conditioner making noise", True),
        ("gas refill for my split unit", True),
        ("AC installation", True),
        ("Washing machine repair", False),
        ("car engine repair", False),
    ],
)
def test_service_matching_uses_the_industry_vocabulary(service: str, expected: bool) -> None:
    assert service_matches(service, "ac_service", []) is expected


def test_generic_words_do_not_create_false_matches() -> None:
    assert (
        service_matches("car engine repair", "ac_service", ["AC repair"]) is False
    )  # only "repair" shared


def test_configured_services_replace_the_industry_defaults() -> None:
    assert service_matches("duct cleaning please", "ac_service", ["Duct cleaning"]) is True
    assert service_matches("AC not cooling", "ac_service", ["Duct cleaning"]) is False


def test_no_vocabulary_means_no_judgement() -> None:
    assert service_matches("anything", "other", []) is None
    assert reason(evaluate(complete(industry="other")), "service_offered").kind == "not_applicable"


def test_unrecognised_service_costs_points_but_never_disqualifies() -> None:
    result = evaluate(complete(service="Washing machine repair", intent="book_visit"))
    assert reason(result, "service_offered").points == 0
    assert "could not be matched" in reason(result, "service_offered").text
    assert result.outcome == "qualified" and result.stage == "BOOKING_REQUESTED"


@pytest.mark.parametrize(
    ("location", "area", "expected"),
    [
        ("Indiranagar, Bengaluru", "Bengaluru, Whitefield", True),
        ("Flat 9, Green Park", "Green Park and Hauz Khas", True),
        ("HSR Layout", "BTM Layout", False),  # "layout" is not a place name
        ("Chennai", "Bengaluru", False),
        ("Koramangala 5th Block", "koramangala", True),
    ],
)
def test_service_area_matching(location: str, area: str, expected: bool) -> None:
    assert area_matches(location, area) is expected


def test_unmatched_area_is_soft() -> None:
    result = evaluate(complete(service_area="Chennai"))
    assert reason(result, "service_area_match").points == 0
    assert result.outcome == "qualified"  # the team confirms; nobody is turned away by a regex


# ------------------------------------------------------------------ stages


def test_stage_new_and_contacted() -> None:
    assert evaluate(make()).stage == "NEW"
    assert evaluate(make(status="contacted")).stage == "CONTACTED"
    assert evaluate(make(status="engaged", service="AC repair")).stage == "CONTACTED"


def test_stage_qualified_needs_all_five_details_and_the_minimum_score() -> None:
    four = complete()
    four = dataclasses.replace(four, preferred_time=None)
    assert evaluate(four).stage == "CONTACTED" and evaluate(four).missing == ["preferred_time"]
    assert evaluate(complete()).stage == "QUALIFIED"
    assert evaluate(complete()).score >= QUALIFIED_MIN_SCORE


def test_all_five_details_but_a_score_below_the_minimum_is_not_qualified() -> None:
    weak = complete(service="Washing machine repair", service_area="Chennai", customer_replied=True)
    weak = dataclasses.replace(weak, customer_name="x", intent="complaint", customer_replied=False)
    result = evaluate(weak)
    assert not result.missing
    assert result.score < QUALIFIED_MIN_SCORE and result.outcome == "in_progress"
    assert result.stage == "CONTACTED"


def test_stage_booking_requested_needs_qualified_plus_book_visit_intent() -> None:
    assert evaluate(complete(intent="book_visit")).stage == "BOOKING_REQUESTED"
    assert evaluate(complete(intent="ask_price")).stage == "QUALIFIED"
    partial = dataclasses.replace(complete(intent="book_visit"), location=None)
    assert evaluate(partial).stage == "CONTACTED"  # wants a visit, but details are missing
    assert (
        "no appointment exists yet"
        in reason(evaluate(complete(intent="book_visit")), "stage_booking_requested").text
    )


@pytest.mark.parametrize("urgency", ["high", "emergency"])
def test_stage_urgent(urgency: str) -> None:
    result = evaluate(make(urgency=urgency, status="engaged"))
    assert result.stage == "URGENT" and urgency in reason(result, "stage_urgent").text


def test_urgent_outranks_needs_human_which_outranks_qualified() -> None:
    assert evaluate(complete(urgency="emergency", needs_human=True)).stage == "URGENT"
    assert (
        evaluate(complete(needs_human=True, handoff_reason="customer_upset")).stage == "NEEDS_HUMAN"
    )
    assert (
        "customer_upset"
        in reason(
            evaluate(complete(needs_human=True, handoff_reason="customer_upset")),
            "stage_needs_human",
        ).text
    )


@pytest.mark.parametrize(
    ("over", "blocker_text"),
    [
        ({"phone": "12345"}, "phone number is not valid"),
        ({"phone": ""}, "phone number is not valid"),
        ({"opted_out": True}, "opted out"),
        ({"intent": "not_interested"}, "no longer want"),
    ],
)
def test_stage_unqualified_only_from_hard_blockers(
    over: dict[str, object], blocker_text: str
) -> None:
    result = evaluate(complete(**over))
    assert result.stage == "UNQUALIFIED" and result.outcome == "unqualified"
    assert any(blocker_text in b for b in result.blockers)
    assert any(r.kind == "blocker" and blocker_text in r.text for r in result.reasons)


def test_a_complete_lead_with_a_blocker_is_still_unqualified() -> None:
    assert evaluate(complete(intent="not_interested")).outcome == "unqualified"


def test_urgent_does_not_rescue_an_unqualified_lead() -> None:
    assert evaluate(complete(intent="not_interested", urgency="emergency")).stage == "UNQUALIFIED"


def test_stage_booked_and_closed_override_everything() -> None:
    assert (
        evaluate(complete(status="booked", urgency="emergency", needs_human=True)).stage == "BOOKED"
    )
    for status in ("completed", "lost", "unresponsive", "spam"):
        result = evaluate(complete(status=status, urgency="emergency", needs_human=True))
        assert result.stage == "CLOSED" and status in reason(result, "stage_closed").text


def test_manual_qualified_status_does_not_fake_a_qualified_stage() -> None:
    """The stage comes from the rules, not from a status someone typed."""
    assert evaluate(make(status="qualified", service="AC repair")).stage == "CONTACTED"


# ------------------------------------------------------------------ reasons and honesty


def test_reasons_start_with_the_stage_and_explain_every_factor() -> None:
    result = evaluate(complete(intent="ask_price"))
    assert result.reasons[0].kind == "stage" and result.reasons[0].code == "stage_qualified"
    codes = [r.code for r in result.reasons]
    for factor in WEIGHTS:
        assert factor in codes
    assert len(codes) == len(set(codes))


def test_points_shown_in_reasons_add_up_to_the_score() -> None:
    result = evaluate(complete(intent="ask_price", service_area="Bengaluru", urgency="high"))
    earned = sum(r.points for r in result.reasons)
    offered = sum(r.max for r in result.reasons)
    assert result.score == round(100 * earned / offered)


def test_missing_details_are_listed_in_order() -> None:
    result = evaluate(make(status="engaged", service="AC repair"))
    assert result.missing == ["customer_name", "location", "preferred_date", "preferred_time"]
    assert (
        reason(result, "missing_details").text
        == "Still needed: customer name, location, preferred date, preferred time"
    )


FORBIDDEN = (
    "likely to buy",
    "likely to purchase",
    "will buy",
    "will purchase",
    "convert",
    "hot lead",
    "probability",
    "chance of",
)


def test_reason_texts_never_claim_the_customer_will_buy() -> None:
    scenarios = [
        make(),
        complete(),
        complete(intent="book_visit", urgency="emergency", service_area="Bengaluru"),
        complete(intent="not_interested"),
        complete(needs_human=True, handoff_reason="customer_upset"),
        complete(status="booked"),
        complete(status="lost"),
        make(phone="bad"),
    ]
    for data in scenarios:
        text = " ".join(r.text for r in evaluate(data).reasons).lower()
        assert not any(word in text for word in FORBIDDEN), text
    assert "does not predict whether the customer will buy" in describe_rules()["disclaimer"]


def test_rule_description_matches_the_implementation() -> None:
    rules = describe_rules()
    assert sum(f["points"] for f in rules["factors"]) == 100
    assert rules["qualified_min_score"] == QUALIFIED_MIN_SCORE
    assert rules["stage_priority"][0] == "CLOSED" and rules["stage_priority"][-1] == "NEW"
    assert len(rules["stage_priority"]) == 9
    assert set(rules["intent_points"]) >= {"book_visit", "ask_price"}


def test_rules_are_pure_no_ai_no_io() -> None:
    import inspect

    import app.services.qualification as module

    rules_source = inspect.getsource(module.evaluate) + inspect.getsource(module._stage)
    for banned in ("anthropic", "random", "datetime.now", "session", "await ", "httpx"):
        assert banned not in rules_source, banned
    assert "anthropic" not in inspect.getsource(module).lower()


def test_input_is_immutable() -> None:
    data = make()
    with pytest.raises(dataclasses.FrozenInstanceError):
        data.phone = "+1"  # type: ignore[misc]
