"""Production configuration checks.

Run at process start in production (the API refuses to boot with an ERROR) and on demand with
``python -m scripts.check_production_config``. ERRORS are things that make the deployment unsafe or
non-functional; WARNINGS are things that work but that you should decide on knowingly.
"""

from dataclasses import dataclass, field
from urllib.parse import urlparse

from app.core.config import Settings


@dataclass
class Report:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


def _https(url: str) -> bool:
    return url.startswith("https://")


def _local(url: str) -> bool:
    host = urlparse(url).hostname or ""
    return host in {"localhost", "127.0.0.1", "::1"} or host.endswith(".local")


def check_production(s: Settings) -> Report:
    r = Report()
    err, warn = r.errors.append, r.warnings.append

    if not s.is_production:
        warn("APP_ENV is not 'production': the checks below describe what production would need.")

    # ---- transport, origins, database
    for origin in s.cors_origins:
        if not _https(origin) or _local(origin):
            err(
                f"CORS_ORIGINS contains {origin!r}: production origins must be https and not localhost."
            )
    if not _https(s.frontend_url) or _local(s.frontend_url):
        err("FRONTEND_URL must be the public https URL of the web app.")
    if s.database_ssl is None:
        err("DATABASE_URL must require TLS (append ?sslmode=require).")
    if not s.supabase_url and not s.supabase_jwt_secret:
        err(
            "Configure SUPABASE_URL (recommended: verifies asymmetric JWT keys) and/or SUPABASE_JWT_SECRET."
        )
    elif not s.supabase_url:
        warn(
            "SUPABASE_URL is not set: only legacy HS256 tokens are accepted. Set it to verify asymmetric keys."
        )

    # ---- secrets that must exist for the features that are switched on
    if s.calendar_provider == "google" and s.google_client_id and not s.encryption_key:
        err("ENCRYPTION_KEY is required to store Google Calendar tokens.")
    if s.messaging_provider == "whatsapp_cloud" and not s.whatsapp_configured:
        err(
            "MESSAGING_PROVIDER=whatsapp_cloud needs WHATSAPP_ACCESS_TOKEN, WHATSAPP_APP_SECRET and WHATSAPP_VERIFY_TOKEN."
        )
    if s.messaging_provider == "simulated":
        warn(
            "MESSAGING_PROVIDER=simulated: no WhatsApp message reaches a customer (they are only marked "
            "sent inside the app). Fine until you have completed the WhatsApp checklist, then set it to whatsapp_cloud."
        )
    elif not s.whatsapp_channel_approval_required:
        err(
            "WHATSAPP_CHANNEL_APPROVAL is false in production: any business could connect another "
            "business's WhatsApp number. Remove it or set it to true."
        )
    if not s.telephony_number_approval_required:
        err(
            "TELEPHONY_NUMBER_APPROVAL is false in production: any business could register another "
            "business's number and receive its missed callers."
        )
    if s.razorpay_configured:
        if s.razorpay_webhook_secret is None:
            err("RAZORPAY_WEBHOOK_SECRET is required when Razorpay keys are set.")
        missing = [
            n for n in ("starter", "growth", "pro") if not getattr(s, f"razorpay_plan_id_{n}")
        ]
        if missing:
            err(
                f"Missing Razorpay plan ids: {', '.join(missing)} (run scripts/sync_razorpay_plans.py --create)."
            )
    else:
        warn(
            "Razorpay is not configured: nobody can subscribe. Set the RAZORPAY_* variables to take payments."
        )
    if not s.billing_enforced:
        err("BILLING_ENFORCED must be true.")
    if s.anthropic_api_key is None:
        warn("ANTHROPIC_API_KEY is not set: the assistant cannot reply.")
    if s.webhook_signing_secret is not None:
        warn(
            "WEBHOOK_SIGNING_SECRET enables the simulated missed-call webhook (a development tool): unset it in production."
        )
    if s.exotel_configured and not s.exotel_allowed_ips:
        warn(
            "EXOTEL_ALLOWED_IPS is empty: Exotel webhooks are protected by the URL token alone. Ask Exotel support for their IPs."
        )

    # ---- protections that depend on deployment shape
    if not s.rate_limit_enabled:
        err("RATE_LIMIT_ENABLED must be true.")
    if s.trusted_proxy_hops < 1:
        warn(
            "TRUSTED_PROXY_HOPS is 0. Behind Render (or any reverse proxy) every request then appears to come from "
            "the proxy, so rate limits become one shared bucket and IP allowlists see the proxy. Set it to 1."
        )
    if s.telephony_trusted_proxy_hops == 0 and s.exotel_allowed_ips:
        err(
            "EXOTEL_ALLOWED_IPS is set but TELEPHONY_TRUSTED_PROXY_HOPS is 0: the allowlist would see the proxy's address."
        )
    if s.sentry_dsn is None:
        warn(
            "SENTRY_DSN is not set: unhandled errors are only in the logs. Set it (or another error tracker)."
        )
    if s.log_level.upper() == "DEBUG":
        warn("LOG_LEVEL=DEBUG in production is noisy and slower.")
    return r
