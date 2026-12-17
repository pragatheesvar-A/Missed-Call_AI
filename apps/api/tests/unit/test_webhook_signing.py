import pytest

from app.integrations.telephony.simulated import SignatureError, sign, verify

SECRET = "s3cret"
BODY = b'{"call_id":"c1"}'
NOW = 1_800_000_000.0


def check(**overrides: object) -> None:
    kwargs: dict[str, object] = {
        "timestamp_header": str(int(NOW)),
        "signature_header": sign(SECRET, int(NOW), BODY),
        "body": BODY,
        "tolerance_seconds": 300,
        "now": NOW,
    }
    verify(SECRET, **{**kwargs, **overrides})  # type: ignore[arg-type]


def test_valid_signature_passes() -> None:
    check()


def test_signature_is_deterministic_and_versioned() -> None:
    assert sign(SECRET, 1, b"x") == sign(SECRET, 1, b"x")
    assert sign(SECRET, 1, b"x").startswith("v1=")
    assert sign(SECRET, 1, b"x") != sign(SECRET, 2, b"x")  # timestamp is part of the MAC
    assert sign(SECRET, 1, b"x") != sign("other", 1, b"x")


@pytest.mark.parametrize(
    ("overrides", "reason"),
    [
        ({"timestamp_header": None}, "missing_headers"),
        ({"signature_header": None}, "missing_headers"),
        ({"signature_header": ""}, "missing_headers"),
        ({"timestamp_header": "abc"}, "bad_timestamp"),
        ({"timestamp_header": str(int(NOW) - 301)}, "stale_timestamp"),
        ({"timestamp_header": str(int(NOW) + 301)}, "stale_timestamp"),
        ({"body": b'{"call_id":"c2"}'}, "bad_signature"),
        ({"signature_header": "v1=00"}, "bad_signature"),
    ],
)
def test_rejections_carry_a_reason_for_logs(overrides: dict[str, object], reason: str) -> None:
    with pytest.raises(SignatureError) as exc:
        check(**overrides)
    assert exc.value.reason == reason


def test_tolerance_boundary_is_inclusive() -> None:
    ts = int(NOW) - 300
    check(timestamp_header=str(ts), signature_header=sign(SECRET, ts, BODY))
