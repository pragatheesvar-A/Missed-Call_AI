"""The production configuration gate, and the Sentry scrubber."""

import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.core.monitoring import init_monitoring, scrub_event, scrub_text
from app.core.prodcheck import check_production

GOOD: dict[str, object] = {
    "app_env": "production",
    "database_url": "postgresql://u:p@db.example.com:5432/postgres?sslmode=require",
    "supabase_url": "https://abc.supabase.co",
    "cors_origins": "https://app.example.com",
    "frontend_url": "https://app.example.com",
    "encryption_key": "k" * 44,
    "razorpay_key_id": "rzp_live_x",
    "razorpay_key_secret": "s" * 20,
    "razorpay_webhook_secret": "w" * 20,
    "razorpay_plan_id_starter": "plan_a",
    "razorpay_plan_id_growth": "plan_b",
    "razorpay_plan_id_pro": "plan_c",
    "anthropic_api_key": "sk-ant-x",
    "messaging_provider": "whatsapp_cloud",
    "whatsapp_access_token": "t" * 30,
    "whatsapp_app_secret": "a" * 30,
    "whatsapp_verify_token": "v" * 30,
    "trusted_proxy_hops": 1,
    "sentry_dsn": "https://k@o.ingest.sentry.io/1",
    # The test process sets these in the environment; a clean production config has neither.
    "webhook_signing_secret": None,
    "exotel_webhook_token": None,
    "telephony_mock_secret": None,
}


def make(**kw: object) -> Settings:
    return Settings(_env_file=None, **{**GOOD, **kw})  # type: ignore[arg-type]


def test_a_correct_production_configuration_passes_cleanly() -> None:
    report = check_production(make())
    assert report.ok and report.errors == [] and report.warnings == []


@pytest.mark.parametrize(
    ("override", "fragment"),
    [
        ({"cors_origins": "http://app.example.com"}, "CORS_ORIGINS"),
        ({"cors_origins": "https://localhost:3000"}, "CORS_ORIGINS"),
        ({"frontend_url": "http://app.example.com"}, "FRONTEND_URL"),
        ({"database_url": "postgresql://u:p@db.example.com:5432/postgres"}, "TLS"),
        ({"rate_limit_enabled": False}, "RATE_LIMIT_ENABLED"),
        ({"razorpay_plan_id_pro": None}, "Razorpay plan ids"),
        ({"whatsapp_channel_approval": False}, "WHATSAPP_CHANNEL_APPROVAL"),
        ({"telephony_number_approval": False}, "TELEPHONY_NUMBER_APPROVAL"),
    ],
)
def test_unsafe_settings_are_errors(override: dict[str, object], fragment: str) -> None:
    report = check_production(make(**override))
    assert not report.ok and any(fragment in e for e in report.errors), report.errors


@pytest.mark.parametrize(
    ("override", "fragment"),
    [
        ({"trusted_proxy_hops": 0}, "TRUSTED_PROXY_HOPS"),
        ({"sentry_dsn": None}, "SENTRY_DSN"),
        ({"anthropic_api_key": None}, "ANTHROPIC_API_KEY"),
        ({"webhook_signing_secret": "d" * 32}, "WEBHOOK_SIGNING_SECRET"),
        ({"log_level": "DEBUG"}, "LOG_LEVEL"),
        ({"razorpay_key_id": None, "razorpay_key_secret": None}, "Razorpay is not configured"),
        ({"exotel_webhook_token": "t" * 32}, "EXOTEL_ALLOWED_IPS"),
        (
            {
                "messaging_provider": "simulated",
                "whatsapp_access_token": None,
                "whatsapp_app_secret": None,
                "whatsapp_verify_token": None,
            },
            "MESSAGING_PROVIDER=simulated",
        ),
    ],
)
def test_risky_but_working_settings_are_warnings_not_errors(
    override: dict[str, object], fragment: str
) -> None:
    report = check_production(make(**override))
    assert report.ok, report.errors
    assert any(fragment in w for w in report.warnings), report.warnings


def test_the_dangerous_combinations_are_refused_when_the_settings_are_built() -> None:
    for bad in (
        {"calendar_provider": "mock"},
        {"cors_origins": "*"},
        {"billing_enforced": False},
        {"telephony_mock_secret": "m" * 32},
        {"exotel_webhook_token": "short"},
        {"whatsapp_access_token": None},  # provider is whatsapp_cloud but a credential is missing
        {"razorpay_webhook_secret": None},
    ):
        with pytest.raises(ValidationError):
            make(**bad)


def test_the_health_of_a_development_config_is_described_not_enforced() -> None:
    report = check_production(make(app_env="development"))
    assert any("APP_ENV" in w for w in report.warnings)


# ------------------------------------------------------------------------------- monitoring


def test_scrub_text_removes_phone_numbers_and_emails() -> None:
    out = scrub_text("failed for +91 98111 00001 / 09811100001 and asha@example.com")
    assert "9811" not in out and "asha@" not in out and "[number]" in out and "[email]" in out


def test_scrub_event_strips_bodies_credentials_and_identity() -> None:
    event = {
        "request": {
            "data": {"message": "my number is 9811100001"},
            "cookies": {"a": "b"},
            "query_string": "token=secret",
            "headers": {
                "Authorization": "Bearer abc",
                "X-Hub-Signature-256": "sha256=1",
                "Accept": "*/*",
            },
        },
        "user": {"email": "a@b.co"},
        "server_name": "host",
        "exception": {"values": [{"value": "could not send to +919811100001"}]},
        "message": "hello a@b.co",
    }
    out = scrub_event(event)
    assert out is not None
    req = out["request"]
    assert "data" not in req and "cookies" not in req and "query_string" not in req
    assert req["headers"]["Authorization"] == "[redacted]"
    assert req["headers"]["X-Hub-Signature-256"] == "[redacted]"
    assert req["headers"]["Accept"] == "*/*"
    assert "user" not in out and "server_name" not in out
    assert "9811" not in out["exception"]["values"][0]["value"] and "[email]" in out["message"]


def test_monitoring_is_off_without_a_dsn_and_never_raises() -> None:
    assert init_monitoring(make(sentry_dsn=None)) is False


def test_a_real_sentry_event_is_scrubbed_before_it_would_be_sent() -> None:
    """Pushes an exception through the real SDK, with the real production options and a capturing
    transport (nothing is sent anywhere), and checks no customer data is in what would be sent."""
    sentry_sdk = pytest.importorskip("sentry_sdk")
    from app.core.monitoring import sdk_options

    captured: list[dict[str, object]] = []
    sentry_sdk.init(**sdk_options(make()), transport=lambda event: captured.append(event))

    def handle(customer_message: str) -> None:
        phone = (
            "+91 98" + "111 00001"
        )  # built at runtime so this test file never contains the number itself
        raise RuntimeError(f"could not message {phone} ({customer_message})")

    try:
        try:
            handle("write to asha" + "@example.com")
        except RuntimeError as exc:
            sentry_sdk.capture_exception(exc)
        sentry_sdk.flush()
    finally:
        sentry_sdk.init()  # turn it off again for other tests
    assert len(captured) == 1
    text = str(captured[0])
    assert "98111" not in text and "asha@example.com" not in text
    assert "[number]" in text and "[email]" in text
    assert "'vars'" not in text  # stack-frame local variables are never sent
