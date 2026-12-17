"""Optional error tracking (Sentry). Off unless SENTRY_DSN is set and ``sentry-sdk`` is installed.

Privacy first: no default PII, and every event is scrubbed before it leaves the process. Request
bodies, cookies, auth headers, phone numbers and e-mail addresses are removed, because this system
handles customers' conversations.
"""

import logging
import re
from typing import Any

from app.core.config import Settings

logger = logging.getLogger(__name__)

_PHONE = re.compile(r"\+?\d[\d\s().-]{7,}\d")
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_SENSITIVE_HEADERS = {
    "authorization",
    "cookie",
    "x-hub-signature-256",
    "x-razorpay-signature",
    "x-webhook-signature",
    "x-mock-secret",
}


def scrub_text(value: str) -> str:
    return _EMAIL.sub("[email]", _PHONE.sub("[number]", value))


def _scrub_deep(value: Any) -> Any:
    """Apply scrub_text to every string inside nested dicts/lists (breadcrumbs, extra data)."""
    if isinstance(value, str):
        return scrub_text(value)
    if isinstance(value, dict):
        return {k: _scrub_deep(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_scrub_deep(v) for v in value]
    return value


def scrub_event(event: Any, hint: Any = None) -> Any:
    """``before_send`` hook: strip anything that could hold customer or credential data."""
    request = event.get("request")
    if isinstance(request, dict):
        request.pop("data", None)
        request.pop("cookies", None)
        request.pop("query_string", None)  # webhook tokens travel in query strings
        headers = request.get("headers")
        if isinstance(headers, dict):
            request["headers"] = {
                k: ("[redacted]" if k.lower() in _SENSITIVE_HEADERS else v)
                for k, v in headers.items()
            }
    event.pop("user", None)
    event.pop("server_name", None)
    for entry in (event.get("exception") or {}).get("values", []) or []:
        if isinstance(entry.get("value"), str):
            entry["value"] = scrub_text(entry["value"])
        # Stack-frame local variables hold message text and phone numbers: never send.
        for frame in (entry.get("stacktrace") or {}).get("frames", []) or []:
            frame.pop("vars", None)
    if isinstance(event.get("message"), str):
        event["message"] = scrub_text(event["message"])
    if "logentry" in event:
        event["logentry"] = _scrub_deep(event["logentry"])
    if "extra" in event:
        event["extra"] = _scrub_deep(event["extra"])
    crumbs = event.get("breadcrumbs")
    if isinstance(crumbs, dict) and isinstance(crumbs.get("values"), list):
        crumbs["values"] = [
            {k: _scrub_deep(v) for k, v in crumb.items() if k != "data"}
            for crumb in crumbs["values"]
            if isinstance(crumb, dict)
        ]
    return event


def sdk_options(settings: Settings) -> dict[str, Any]:
    """The exact options given to ``sentry_sdk.init`` (a function so tests use the real ones)."""
    if settings.sentry_dsn is None:
        raise ValueError("SENTRY_DSN is not set")
    return {
        "dsn": settings.sentry_dsn.get_secret_value(),
        "environment": settings.app_env,
        "release": settings.app_release,
        "send_default_pii": False,
        "traces_sample_rate": settings.sentry_traces_sample_rate,
        "before_send": scrub_event,
        "max_request_body_size": "never",
        "include_local_variables": False,  # frame locals would carry customer messages and numbers
    }


def init_monitoring(settings: Settings) -> bool:
    """Start Sentry if configured. Returns whether it is active. Never raises."""
    if settings.sentry_dsn is None:
        return False
    try:
        import sentry_sdk
    except ImportError:
        logger.warning("sentry_dsn_set_but_sdk_missing")
        return False
    sentry_sdk.init(**sdk_options(settings))
    logger.info("monitoring_enabled")
    return True
