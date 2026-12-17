"""Phone-number normalisation to E.164, defaulting to India.

Telephony providers hand over numbers in whatever shape their platform uses ("+919876543210",
"09876543210", "919876543210", "0091 98765 43210"...). Everything the rest of the system stores or
compares (customers, business numbers, WhatsApp recipients) is the E.164 form produced here.
Uses Google's libphonenumber data (the ``phonenumbers`` package) rather than hand-rolled rules.
"""

import re
from dataclasses import dataclass

import phonenumbers
from phonenumbers import NumberParseException, PhoneNumberFormat, PhoneNumberType

DEFAULT_REGION = "IN"

# What providers send when the caller withheld their number.
_PLACEHOLDERS = frozenset(
    {
        "anonymous",
        "unknown",
        "restricted",
        "private",
        "unavailable",
        "withheld",
        "null",
        "none",
        "nan",
        "-1",
        "0",
    }
)
_MAX_RAW_LENGTH = 40
_ALLOWED = re.compile(r"^[+\d\s().\-]+$")

# Numbers of these types can be registered on WhatsApp. Landlines, toll-free and premium numbers
# cannot, so a WhatsApp follow-up to them would only fail.
_WHATSAPP_TYPES = frozenset({PhoneNumberType.MOBILE, PhoneNumberType.FIXED_LINE_OR_MOBILE})


@dataclass(frozen=True)
class Phone:
    e164: str  # "+919876543210"
    region: str | None  # ISO country code, e.g. "IN"
    number_type: str  # MOBILE, FIXED_LINE, TOLL_FREE, ...
    whatsapp_capable: bool


_TYPE_NAMES = {v: k for k, v in vars(PhoneNumberType).items() if isinstance(v, int)}


def normalize_phone(raw: str | None, *, default_region: str = DEFAULT_REGION) -> Phone | None:
    """Return the normalised number, or ``None`` when it is missing, withheld or not a valid number."""
    if raw is None:
        return None
    text = raw.strip()
    if not text or len(text) > _MAX_RAW_LENGTH or text.lower() in _PLACEHOLDERS:
        return None
    if not _ALLOWED.match(text):
        return None
    try:
        number = phonenumbers.parse(text, default_region)
    except NumberParseException:
        return None
    if not phonenumbers.is_valid_number(number):
        return None
    kind = phonenumbers.number_type(number)
    return Phone(
        e164=phonenumbers.format_number(number, PhoneNumberFormat.E164),
        region=phonenumbers.region_code_for_number(number),
        number_type=_TYPE_NAMES.get(kind, "UNKNOWN"),
        whatsapp_capable=kind in _WHATSAPP_TYPES,
    )


def mask_phone(value: str | None) -> str:
    """For logs: keep only the last four digits."""
    if not value:
        return "-"
    digits = re.sub(r"\D", "", value)
    return f"***{digits[-4:]}" if len(digits) >= 4 else "***"
