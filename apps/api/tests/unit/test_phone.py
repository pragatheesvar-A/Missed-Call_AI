"""Phone-number normalisation (India first) and log masking."""

import pytest

from app.core.phone import mask_phone, normalize_phone


@pytest.mark.parametrize(
    "raw",
    [
        "+919876543210",
        "919876543210",
        "09876543210",  # the trunk-prefix form Indian carriers and providers commonly send
        "9876543210",
        "0091 98765 43210",  # international access prefix
        "+91 98765-43210",
        "+91 (98765) 43210",
        "  +91 98765 43210  ",
        "0 98765 43210",
    ],
)
def test_every_common_indian_mobile_format_normalises_to_the_same_e164(raw: str) -> None:
    phone = normalize_phone(raw)
    assert phone is not None and phone.e164 == "+919876543210"
    assert phone.region == "IN" and phone.number_type == "MOBILE" and phone.whatsapp_capable


def test_landlines_and_toll_free_numbers_are_valid_but_cannot_receive_whatsapp() -> None:
    landline = normalize_phone("011 2345 6789")
    assert landline and landline.e164 == "+911123456789" and not landline.whatsapp_capable
    assert landline.number_type == "FIXED_LINE"
    toll_free = normalize_phone("1800 123 4567")
    assert toll_free and toll_free.e164 == "+9118001234567" and not toll_free.whatsapp_capable


def test_foreign_numbers_keep_their_own_country() -> None:
    uk = normalize_phone("+44 20 7183 8750")
    assert uk and uk.e164 == "+442071838750" and uk.region == "GB"
    us_mobile = normalize_phone("+1 415 555 2671")
    assert us_mobile and us_mobile.region == "US"


def test_the_default_region_only_applies_when_no_country_code_is_given() -> None:
    assert normalize_phone("2071838750", default_region="GB").e164 == "+442071838750"  # type: ignore[union-attr]
    assert normalize_phone("+919876543210", default_region="GB").e164 == "+919876543210"  # type: ignore[union-attr]


@pytest.mark.parametrize(
    "raw",
    [
        None,
        "",
        "   ",
        "anonymous",
        "Unknown",
        "RESTRICTED",
        "private",
        "unavailable",
        "null",
        "-1",
        "0",
        "12345",  # too short to be a number
        "+919876543",  # truncated
        "98765 43210 ext 5",  # extensions/letters are not accepted
        "tel:+919876543210",
        "+9198765432100000000000000000000000000000000",  # absurdly long
        "not a number",
        "+",
    ],
)
def test_withheld_or_invalid_numbers_return_none(raw: str | None) -> None:
    assert normalize_phone(raw) is None


def test_normalisation_is_idempotent() -> None:
    once = normalize_phone("09876543210")
    assert once is not None
    twice = normalize_phone(once.e164)
    assert twice == once


def test_masking_keeps_only_the_last_four_digits() -> None:
    assert mask_phone("+919876543210") == "***3210"
    assert mask_phone("98") == "***"
    assert mask_phone(None) == "-" and mask_phone("") == "-"
    assert "9876" not in mask_phone("+919876543210")
