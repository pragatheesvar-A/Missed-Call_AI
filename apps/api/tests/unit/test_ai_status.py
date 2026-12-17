"""The AI-configuration report: clear about what is wrong, and never containing the key."""

import logging

import pytest

from app.core.config import Settings
from app.integrations.llm.status import ai_status, log_ai_status

REAL_LOOKING = "sk-ant-api03-Zq8vTESTONLYnotarealkeyZq8vTESTONLYnotarealkey0123456789"


def make(**kw: object) -> Settings:
    base: dict[str, object] = {
        "database_url": "postgresql://u:p@localhost/db",
        "supabase_jwt_secret": "x" * 32,
    }
    return Settings(_env_file=None, **{**base, **kw})  # type: ignore[arg-type]


def test_a_missing_key_is_reported_with_the_fix() -> None:
    s = ai_status(make(anthropic_api_key=None))
    assert not s.configured and not s.usable
    assert "ANTHROPIC_API_KEY is not set" in s.problems[0] and "restart the API" in s.problems[0]


def test_a_blank_key_counts_as_missing() -> None:
    assert not ai_status(make(anthropic_api_key="   ")).configured


def test_a_normal_key_is_usable_with_no_complaints() -> None:
    s = ai_status(make(anthropic_api_key=REAL_LOOKING))
    assert s.configured and s.usable and s.problems == () and s.warnings == ()


@pytest.mark.parametrize(
    "bad",
    [
        "sk-ant-your-key-here",
        "sk-ant-xxxxxxxxxxxx",
        "<paste key>",
        "sk-ant-abc def",
        'sk-ant-"abc"',
    ],
)
def test_placeholders_and_stray_characters_are_problems(bad: str) -> None:
    s = ai_status(make(anthropic_api_key=bad))
    assert s.configured and not s.usable and s.problems


def test_a_key_of_the_wrong_shape_is_only_a_warning() -> None:
    s = ai_status(make(anthropic_api_key="some-gateway-token-123456"))
    assert s.usable and any("sk-ant-" in w for w in s.warnings)


def test_the_startup_line_is_clear_and_never_contains_the_key(
    caplog: pytest.LogCaptureFixture,
) -> None:
    logger = logging.getLogger("test.ai")
    with caplog.at_level(logging.INFO, logger="test.ai"):
        log_ai_status(make(anthropic_api_key=None), logger)
        log_ai_status(make(anthropic_api_key=REAL_LOOKING), logger)
        log_ai_status(make(anthropic_api_key="sk-ant-your-key-here"), logger)
    text = caplog.text
    assert (
        "ai_assistant_disabled" in text
        and "ai_assistant_ready" in text
        and "ai_assistant_misconfigured" in text
    )
    assert REAL_LOOKING not in text and "Zq8vTESTONLY" not in text
    assert "your-key-here" not in text  # not even a placeholder value is echoed


def test_the_settings_object_never_prints_the_key() -> None:
    s = make(anthropic_api_key=REAL_LOOKING)
    assert REAL_LOOKING not in repr(s) and REAL_LOOKING not in str(s.anthropic_api_key)
