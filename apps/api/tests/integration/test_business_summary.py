"""The business summary: every number is counted from the business records, every sentence names its basis,
and nothing appears that the data does not support."""
# ruff: noqa: F811  (a pytest fixture imported from another module is "redefined" by test parameters)

from app.schemas.insights import Measured, PeakWindow
from app.services.summary import interpret
from tests.integration.test_e2e_workflows import API, Shop, shop  # noqa: F401
from tests.integration.test_insights import open_lead, phone, sql


def measured(**over: object) -> Measured:
    base: dict[str, object] = dict(
        missed_calls=0,
        followed_up=0,
        replied=0,
        qualified=0,
        appointments=0,
        open_hot_without_appointment=0,
        top_service=None,
        top_service_count=0,
        peak_customer_window=None,
        avg_first_response_seconds=None,
    )
    base.update(over)
    return Measured(**base)  # type: ignore[arg-type]


# ------------------------------------------------------------------------------------- the rules


def test_a_quiet_business_gets_no_sentences_and_no_invented_rates() -> None:
    assert interpret(measured()) == []
    assert interpret(measured(missed_calls=2, replied=2)) == []  # two calls is not a rate


def test_every_sentence_names_the_measured_fields_it_comes_from() -> None:
    m = measured(
        missed_calls=12,
        followed_up=12,
        replied=7,
        qualified=4,
        appointments=3,
        open_hot_without_appointment=2,
        top_service="AC repair",
        top_service_count=6,
        peak_customer_window=PeakWindow(start_hour=10, messages=9),
        avg_first_response_seconds=14,
    )
    sentences = interpret(m)
    text = " ".join(s.text for s in sentences)
    assert "7 of 12" in text and "58%" in text
    assert "3 appointment(s)" in text and "2 hot lead(s)" in text
    assert "AC repair (6 leads)" in text and "10:00 and 13:00" in text and "14 s" in text
    fields = set(Measured.model_fields)
    assert all(s.basis and set(s.basis) <= fields for s in sentences)


def test_no_sentence_contains_a_number_that_is_not_in_the_measured_block() -> None:
    import re

    m = measured(
        missed_calls=9, replied=4, appointments=2, top_service="Wiring", top_service_count=3
    )
    allowed = {"9", "4", "2", "3", "44"}  # 4/9 = 44%
    for sentence in interpret(m):
        assert set(re.findall(r"\d+", sentence.text)) <= allowed, sentence.text


# --------------------------------------------------------------------------------------- the API


async def test_the_summary_counts_the_real_records_and_only_this_business(
    shop: Shop, make_user, onboard
) -> None:
    replied_lead, replied_conv = await open_lead(shop, phone(1))
    await open_lead(shop, phone(2))
    await open_lead(shop, phone(3))
    await sql(
        shop,
        "update leads set service_type = 'AC repair', first_response_at = now() where id = :i",
        i=replied_lead,
    )
    await sql(
        shop, "update conversations set last_inbound_at = now() where id = :i", i=replied_conv
    )
    await sql(
        shop,
        "update leads set qualification_status = 'qualified', urgency = 'emergency', "
        "qualification_state = 'URGENT' where id = :i",
        i=replied_lead,
    )

    data = await shop.get("/insights/summary", days=7)
    m = data["measured"]
    assert (m["missed_calls"], m["replied"], m["qualified"]) == (3, 1, 1)
    assert m["followed_up"] >= 1 and m["top_service"] == "AC repair" and m["top_service_count"] == 1
    assert m["open_hot_without_appointment"] == 1 and m["appointments"] == 0
    assert data["interpretation_source"] == "rules" and data["days"] == 7
    assert any("1 of 3" in s["text"] for s in data["interpretation"])

    rival = await make_user("rival")
    await onboard(rival, "Rival AC")
    theirs = (await shop.client.get(f"{API}/insights/summary", headers=rival.headers)).json()
    assert theirs["measured"]["missed_calls"] == 0 and theirs["interpretation"] == []


async def test_the_period_is_respected_and_validated(shop: Shop) -> None:
    lead, _ = await open_lead(shop, phone(1))
    await sql(
        shop,
        "update leads set created_at = now() - interval '10 days', missed_call_at = now() - interval '10 days' where id = :i",
        i=lead,
    )
    await sql(
        shop, "update calls set is_missed = true where false"
    )  # (no call rows in this fixture)
    assert (await shop.get("/insights/summary", days=7))["measured"]["missed_calls"] == 0
    assert (await shop.get("/insights/summary", days=30))["measured"]["missed_calls"] == 1
    for bad in (0, 400):
        r = await shop.client.get(f"{API}/insights/summary", params={"days": bad}, headers=shop.h)
        assert r.status_code == 422
    assert (await shop.client.get(f"{API}/insights/summary")).status_code == 401


async def test_an_empty_business_returns_zeros_and_no_advice(shop: Shop) -> None:
    data = await shop.get("/insights/summary")
    assert data["interpretation"] == []
    assert (
        data["measured"]["missed_calls"] == 0 and data["measured"]["peak_customer_window"] is None
    )
    assert data["measured"]["avg_first_response_seconds"] is None
