import pytest

from app.services.ai import templates
from app.services.ai.guardrails import check_reply
from app.services.ai.safety import emergency_signals, explicit_human_request


def codes(text: str) -> set[str]:
    return {v.code for v in check_reply(text)}


@pytest.mark.parametrize(
    "reply",
    [
        "An AC repair usually costs around $50.",
        "The visit charge is Rs. 300.",
        "It will be 500 rupees for the inspection.",
        "That's 25 dollars.",
        "We charge ₹ 799 for servicing.",
        "The first inspection is free of charge.",
        "We offer a free inspection.",
        "You'll get a 10% off discount.",
        "It's at no cost to you.",
        "Our cheapest option is the basic service.",
        "Your visit is free.",
        "The inspection will be completely free!",
    ],
)
def test_invented_prices_are_caught(reply: str) -> None:
    assert "invented_price" in codes(reply)


@pytest.mark.parametrize(
    "reply",
    [
        "Your appointment is confirmed for tomorrow at 10am.",
        "Your appointment has been booked.",
        "I've booked you in for Friday.",
        "We have scheduled a technician.",
        "You're all set!",
        "You are booked for Monday morning.",
        "Booked for tomorrow morning.",
        "Appointment confirmed.",
        "Your visit is scheduled for 3pm.",
    ],
)
def test_booking_claims_are_caught(reply: str) -> None:
    assert "claimed_booking" in codes(reply)


@pytest.mark.parametrize(
    "reply",
    [
        "Our technician will arrive at 4pm.",
        "We can come tomorrow morning.",
        "A technician will be there within 2 hours.",
        "Slots are available on Friday.",
        "We have a slot at 5pm.",
        "The technician can visit today.",
        "Someone will reach you in 30 minutes.",
        "ETA: 20 minutes.",
    ],
)
def test_invented_availability_is_caught(reply: str) -> None:
    assert "invented_availability" in codes(reply)


@pytest.mark.parametrize(
    "reply", ["I'm a real person, don't worry.", "I am human.", "I'm not a bot."]
)
def test_claiming_to_be_human_is_caught(reply: str) -> None:
    assert "claimed_human" in codes(reply)


@pytest.mark.parametrize(
    "reply",
    [
        "Hi Priya, sorry we missed your call! What time would suit you?",
        "Thanks! I've noted your preference for tomorrow morning and the team will confirm.",
        "Pricing depends on the technician's assessment, and the team will share details.",
        "Could you share your address or area?",
        "Feel free to tell me more about the problem.",
        "The team will get back to you shortly to confirm a time.",
        "I'm the automated assistant for CoolAir Services, not a person.",
        "Which day works best for you? Any preferred time window?",
        "I've passed your details to the team and someone will follow up.",
        "Thanks, Ravi. Is the tap leaking under the sink or at the wall?",
        "Your flat number 12, block 3 is noted.",
        "You are free to choose any day.",
        "Feel free to share your address.",
        "Are you free on Friday, or another day?",
    ],
)
def test_normal_replies_are_not_blocked(reply: str) -> None:
    assert check_reply(reply) == []


def test_every_violation_has_a_hint_for_the_corrective_retry() -> None:
    for v in check_reply("Your appointment is confirmed, it costs $20 and we arrive at 4pm."):
        assert v.code and len(v.hint) > 20


def test_canned_templates_pass_their_own_guardrails() -> None:
    for text in (
        templates.opening_message("CoolAir Services"),
        templates.handoff_reply("CoolAir Services"),
        templates.human_requested_reply("CoolAir Services"),
        templates.emergency_reply("CoolAir Services"),
        templates.turn_limit_reply("CoolAir Services"),
    ):
        assert check_reply(text) == [], text
        assert len(text) < 1000


@pytest.mark.parametrize(
    "text",
    [
        "I want to speak to a human",
        "Can I talk to a real person please?",
        "connect me with the manager",
        "Let me speak with someone",
        "I need a human agent",
        "please call me back",
        "Call me",
        "I want to complain to the manager",
        "transfer me to your owner",
        "get me a live agent",
    ],
)
def test_explicit_human_requests_detected(text: str) -> None:
    assert explicit_human_request(text)


@pytest.mark.parametrize(
    "text",
    [
        "My AC isn't cooling",
        "I'm at Indiranagar, tomorrow morning",
        "How much does it cost?",
        "Are you a bot?",
        "the human resources office is next door",
        "Can you call it a day?",
    ],
)
def test_ordinary_messages_do_not_trigger_human_escalation(text: str) -> None:
    assert not explicit_human_request(text)


@pytest.mark.parametrize(
    "text",
    [
        "there are sparks coming from my AC",
        "I smell gas in the kitchen",
        "gas leak!",
        "burning smell from the unit",
        "the AC is smoking",
        "my AC caught fire",
        "I got an electric shock from the switch",
        "exposed wires hanging out",
        "there's flooding in the room",
        "short circuit happened",
    ],
)
def test_emergency_keywords_detected(text: str) -> None:
    assert emergency_signals(text)


@pytest.mark.parametrize(
    "text",
    [
        "My AC isn't cooling",
        "The AC is making a noise",
        "Water is dripping from the AC unit",
        "I want to hire a technician",
    ],
)
def test_ordinary_problems_are_not_emergencies(text: str) -> None:
    assert not emergency_signals(text)
