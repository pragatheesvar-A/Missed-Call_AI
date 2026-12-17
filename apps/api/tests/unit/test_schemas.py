import pytest
from pydantic import ValidationError

from app.schemas.businesses import BusinessCreate, BusinessUpdate
from app.schemas.leads import LeadUpdate
from app.schemas.settings import SettingsUpdate
from app.services.leads import _escape_like


def test_business_create_trims_and_validates() -> None:
    b = BusinessCreate(name="  Cool Air  ", industry="ac_service", owner_phone="+919876543210")
    assert b.name == "Cool Air"
    assert b.timezone == "UTC"


@pytest.mark.parametrize("phone", ["9876543210", "+0123456789", "+12", "+1 555 010 0000", "abc"])
def test_bad_phone_rejected(phone: str) -> None:
    with pytest.raises(ValidationError):
        BusinessCreate(name="x", industry="other", owner_phone=phone)


def test_unknown_fields_rejected() -> None:
    with pytest.raises(ValidationError):
        BusinessCreate(name="x", industry="other", status="suspended")  # type: ignore[call-arg]


def test_null_rejected_for_non_nullable_patch_fields() -> None:
    with pytest.raises(ValidationError):
        BusinessUpdate.model_validate({"name": None})
    with pytest.raises(ValidationError):
        LeadUpdate.model_validate({"status": None})
    with pytest.raises(ValidationError):
        SettingsUpdate.model_validate({"timezone": None})


def test_null_allowed_for_nullable_patch_fields() -> None:
    update = LeadUpdate.model_validate({"location": None})
    assert update.model_dump(exclude_unset=True) == {"location": None}


def test_settings_timezone_validated() -> None:
    assert SettingsUpdate(timezone="Asia/Kolkata").timezone == "Asia/Kolkata"
    with pytest.raises(ValidationError):
        SettingsUpdate(timezone="Mars/Olympus")


@pytest.mark.parametrize(
    "hours",
    [
        {"funday": [{"start": "09:00", "end": "17:00"}]},
        {"mon": [{"start": "9:00", "end": "17:00"}]},
        {"mon": [{"start": "25:00", "end": "26:00"}]},
        {"mon": [{"start": "17:00", "end": "09:00"}]},
        {"mon": [{"start": "09:00", "end": "12:00"}, {"start": "11:00", "end": "15:00"}]},
    ],
)
def test_invalid_working_hours(hours: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        SettingsUpdate.model_validate({"working_hours": hours})


def test_valid_working_hours_with_split_shift() -> None:
    hours = {
        "mon": [{"start": "09:00", "end": "13:00"}, {"start": "14:00", "end": "18:00"}],
        "sun": [],
    }
    assert SettingsUpdate.model_validate({"working_hours": hours}).working_hours is not None


def test_service_limit() -> None:
    with pytest.raises(ValidationError):
        SettingsUpdate.model_validate({"services": [{"name": f"s{i}"} for i in range(31)]})


def test_appointment_duration_bounds() -> None:
    for bad in (0, 14, 481):
        with pytest.raises(ValidationError):
            SettingsUpdate(appointment_duration_minutes=bad)


def test_like_wildcards_are_escaped() -> None:
    assert _escape_like("50%_off\\") == r"50\%\_off\\"
