"""Canned, model-free messages. Used where an LLM must not (or cannot) write the text:
the business-initiated opening (a pre-approved WhatsApp template in Phase 7) and safe fallbacks.
"""

OPENING_TEMPLATE_NAME = "missed_call_greeting"


def opening_message(business_name: str) -> str:
    return (
        f"Hi, this is the automated assistant for {business_name}. Sorry we missed your call! "
        "I can help get your request to the team. Could you tell me your name and what you need "
        "help with?"
    )


def handoff_reply(business_name: str) -> str:
    """Safe reply when the model is unavailable or produced something we can't send."""
    return (
        f"Thanks for your message. I've passed your details to the {business_name} team and a "
        "member of the team will get back to you shortly."
    )


def human_requested_reply(business_name: str) -> str:
    return (
        f"Of course. I've asked a member of the {business_name} team to follow up with you "
        "personally, and I've passed on everything you've told me so far."
    )


def emergency_reply(business_name: str) -> str:
    return (
        "That sounds urgent. For your safety, please switch off the power to the affected "
        "appliance at the mains if it is safe to do so, and keep away from it. "
        f"I've alerted the {business_name} team right now and someone will contact you as soon "
        "as possible. If anyone is in danger, please call your local emergency number."
    )


def turn_limit_reply(business_name: str) -> str:
    return (
        f"Thanks for chatting. I'm passing this conversation to the {business_name} team so a "
        "person can help you from here."
    )
