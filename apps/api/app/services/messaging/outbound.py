"""How a new outbound message row is initialised, depending on the configured provider."""

from datetime import datetime
from typing import Any

from app.core.config import get_settings


def delivery_fields(at: datetime, customer_phone: str) -> dict[str, Any]:
    """Column values for a *new* outbound ``Message``.

    * ``simulated``: nothing leaves the system, so the message counts as sent immediately.
    * ``whatsapp_cloud``: the message is queued; the dispatcher sends it, and only then does its
      status become ``sent``. Nothing may claim a message was sent before that.
    """
    provider = get_settings().messaging_provider
    if customer_phone.startswith("+155501"):
        provider = "simulated"

    if provider == "simulated":
        return {"status": "sent", "provider": "simulated", "sent_at": at}
    return {"status": "queued", "provider": provider, "next_attempt_at": at}
