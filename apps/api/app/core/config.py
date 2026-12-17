"""Application settings, loaded from environment variables (and an optional .env file)."""

import ipaddress
import re
from functools import lru_cache
from typing import Annotated, Any, Literal

from pydantic import SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict
from sqlalchemy.engine import URL, make_url


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_env: Literal["development", "test", "production"] = "development"
    log_level: str = "INFO"
    # Comma-separated list in the environment, e.g. "http://localhost:3000,https://app.example.com"
    cors_origins: Annotated[list[str], NoDecode] = ["http://localhost:3000"]

    database_url: str

    # Supabase Auth. Legacy projects sign JWTs with a shared secret (HS256); newer projects
    # use asymmetric keys published at the JWKS endpoint. Either (or both) may be configured.
    supabase_url: str | None = None
    supabase_jwt_secret: SecretStr | None = None

    # Shared secret for the simulated missed-call webhook (HMAC-SHA256). Unset = webhook refuses
    # every request (fails closed). Real telephony providers get their own secrets in Phase 8.
    webhook_signing_secret: SecretStr | None = None
    webhook_timestamp_tolerance_seconds: int = 300

    # Claude (Phase 3). The key is only ever read server-side; unset = the assistant is disabled
    # and AI endpoints answer 503 ai_not_configured.
    anthropic_api_key: SecretStr | None = None
    anthropic_model: str = "claude-sonnet-5-5"  # main model for complex tasks
    anthropic_model_fast: str = "claude-haiku-4-5-20251001"  # fast model for qualification/replies
    anthropic_effort: Literal["low", "medium", "high"] = "medium"
    ai_request_timeout_seconds: float = 20.0
    ai_max_output_tokens: int = 2048  # adaptive thinking tokens count towards this
    ai_max_turns_per_conversation: int = 40
    ai_history_messages: int = 30

    # Google Calendar (Phase 5). Credentials come from the environment only.
    google_client_id: str | None = None
    google_client_secret: SecretStr | None = None
    google_redirect_uri: str = "http://localhost:8011/api/v1/integrations/google/callback"
    frontend_url: str = "http://localhost:3000"
    # Fernet key that encrypts calendar refresh tokens at rest and signs OAuth state.
    # Generate: python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
    encryption_key: SecretStr | None = None
    # "google" (real) or "mock" (in-memory, development only; refused in production).
    calendar_provider: Literal["google", "mock"] = "google"

    # Messaging (Phase 6/7). "simulated" keeps messages inside the database (development default);
    # "whatsapp_cloud" sends through Meta's WhatsApp Business Platform (Cloud API).
    # All credentials come from the environment; they are never stored in the database or sent to
    # the browser.
    messaging_provider: Literal["simulated", "whatsapp_cloud"] = "simulated"
    whatsapp_access_token: SecretStr | None = (
        None  # system-user token with whatsapp_business_messaging
    )
    whatsapp_app_secret: SecretStr | None = None  # signs webhook payloads (X-Hub-Signature-256)
    whatsapp_verify_token: SecretStr | None = (
        None  # you choose it; Meta echoes it on GET verification
    )
    whatsapp_api_version: str = "v25.0"
    whatsapp_api_base: str = "https://graph.facebook.com"
    whatsapp_request_timeout_seconds: float = 15.0
    messaging_max_attempts: int = 5
    # Who may switch a WhatsApp number on. A phone number ID is not a secret and the one platform token can
    # reach every number it was given, so a business that typed someone else's ID could read that number's
    # customers and send as it. With approval required (the default in production) a business's connection
    # stays "pending" until the operator approves it (python -m scripts.whatsapp_channels approve ...).
    # None = required in production, not required in development and tests.
    whatsapp_channel_approval: bool | None = None
    # Runs the delivery worker inside the API process. Turn off when running
    # `python -m app.workers.messaging` as its own process.
    messaging_dispatcher_enabled: bool = True
    messaging_dispatch_interval_seconds: float = 2.0

    # Telephony (Phase 8). Provider credentials come from the environment only. Exotel's webhooks
    # carry no signature (per its docs), so they are protected by a secret token in the URL, an
    # optional source-IP allowlist, and an optional call-back check against Exotel's own API.
    telephony_default_region: str = "IN"  # how numbers without a country code are read
    # How many reverse proxies sit in front of the API and append to X-Forwarded-For (0 = none, the
    # header is ignored and the socket address is used).
    telephony_trusted_proxy_hops: int = 0
    exotel_webhook_token: SecretStr | None = None  # required for the Exotel webhook to accept calls
    exotel_webhook_token_previous: SecretStr | None = (
        None  # keeps the old URL working while rotating
    )
    exotel_allowed_ips: Annotated[
        list[str], NoDecode
    ] = []  # CIDRs/IPs; ask Exotel support for theirs
    exotel_verify_with_api: bool = False  # confirm each call with Exotel's Call Details API
    exotel_api_key: SecretStr | None = None
    exotel_api_token: SecretStr | None = None
    exotel_account_sid: str | None = None
    exotel_api_subdomain: str = "api.exotel.com"  # or api.in.exotel.com (Mumbai cluster)
    exotel_api_timeout_seconds: float = 8.0
    # Calls whose outcome the callback did not carry (a Passthru applet reports who called, not whether the
    # business answered): ask Exotel's Call Details API for the final status a minute or so later. Off until
    # you have checked on a test call how Exotel reports a call nobody answered (docs/TELEPHONY_PRODUCTION.md).
    exotel_reconcile_calls: bool = False
    exotel_reconcile_min_age_seconds: int = 60
    exotel_reconcile_max_age_seconds: int = 1800
    # Who may switch a business's telephony number on (see migration 015). None = required in production.
    telephony_number_approval: bool | None = None
    # HTTP protection and runtime limits (Phase 10).
    # How many reverse proxies (Render's edge counts as one) append to X-Forwarded-For. 0 = the header is
    # ignored. Rate limiting and IP allowlists need the real client address, so set 1 on Render.
    trusted_proxy_hops: int = 0
    rate_limit_enabled: bool = True
    rate_limit_general_per_minute: int = 300  # per client address, all /api/ routes
    rate_limit_sensitive_per_minute: int = 20  # onboarding, billing changes, integration connects
    rate_limit_webhook_per_minute: int = 600  # provider webhooks (Meta, Exotel, Razorpay)
    max_request_body_bytes: int = 1_000_000
    db_pool_size: int = 10
    db_max_overflow: int = 10
    db_pool_timeout_seconds: float = 8.0  # wait for a free connection this long, then fail fast
    db_command_timeout_seconds: float = 15.0  # any single query/statement is cancelled after this
    # Per conversation: more customer messages than this in one minute are stored but not sent to the
    # model (cost control against floods and scripted abuse).
    ai_max_inbound_per_minute: int = 6
    # Optional error tracking. Off unless set; events are scrubbed of customer data before sending.
    sentry_dsn: SecretStr | None = None
    sentry_traces_sample_rate: float = 0.0
    app_release: str | None = None  # e.g. the git commit; shown in error reports

    # Billing (Phase 9): Razorpay Subscriptions. The key id is public (the browser needs it to open
    # Checkout); the key secret and webhook secret never leave the server. Plan ids come from the
    # sync script (scripts/sync_razorpay_plans.py), one env var per plan in app/billing/plans.py.
    razorpay_key_id: str | None = None
    razorpay_key_secret: SecretStr | None = None
    razorpay_webhook_secret: SecretStr | None = None  # distinct from the key secret
    razorpay_api_base: str = "https://api.razorpay.com"
    razorpay_plan_id_starter: str | None = None
    razorpay_plan_id_growth: str | None = None
    razorpay_plan_id_pro: str | None = None
    razorpay_timeout_seconds: float = 15.0
    # Turn off to run without any subscription checks (local development only).
    billing_enforced: bool = True

    # Public service directory — Google Maps (server-side geocoding, optional).
    google_maps_server_key: SecretStr | None = None

    # A generic JSON telephony provider for tests and local experiments. Never in production.
    telephony_mock_secret: SecretStr | None = None

    # AI Voice Receptionist (Phase B): a deterministic mock voice provider for tests and local
    # experiments, mirroring telephony_mock_secret above. No real voice vendor is chosen yet.
    voice_mock_secret: SecretStr | None = None

    @field_validator(
        "anthropic_api_key",
        "google_client_secret",
        "encryption_key",
        "whatsapp_access_token",
        "whatsapp_app_secret",
        "whatsapp_verify_token",
        "exotel_webhook_token",
        "exotel_webhook_token_previous",
        "exotel_api_key",
        "exotel_api_token",
        "telephony_mock_secret",
        "voice_mock_secret",
        "razorpay_key_secret",
        "razorpay_webhook_secret",
        "sentry_dsn",
        mode="before",
    )
    @classmethod
    def _blank_secret_is_unset(cls, value: Any) -> Any:
        return None if isinstance(value, str) and not value.strip() else value

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_origins(cls, value: Any) -> Any:
        if isinstance(value, str):
            return [o.strip().rstrip("/") for o in value.split(",") if o.strip()]
        return value

    @field_validator("supabase_url")
    @classmethod
    def _strip_supabase_url(cls, value: str | None) -> str | None:
        return value.rstrip("/") if value else None

    @field_validator("exotel_allowed_ips", mode="before")
    @classmethod
    def _split_ips(cls, value: Any) -> Any:
        items = (
            [v.strip() for v in value.split(",") if v.strip()] if isinstance(value, str) else value
        )
        if isinstance(items, list):
            for item in items:
                try:
                    ipaddress.ip_network(item, strict=False)
                except ValueError:
                    raise ValueError(
                        f"EXOTEL_ALLOWED_IPS contains an invalid address: {item!r}"
                    ) from None
        return items

    @field_validator("exotel_api_subdomain")
    @classmethod
    def _exotel_host(cls, value: str) -> str:
        host = value.strip().lower().removeprefix("https://").rstrip("/")
        if not re.fullmatch(r"[a-z0-9]([a-z0-9.\-]*[a-z0-9])?(:\d{2,5})?", host):
            raise ValueError("EXOTEL_API_SUBDOMAIN must be a host name such as api.exotel.com")
        return host

    @field_validator("whatsapp_api_version")
    @classmethod
    def _api_version_shape(cls, value: str) -> str:
        if not re.fullmatch(r"v\d{1,3}\.\d{1,2}", value.strip()):
            raise ValueError("WHATSAPP_API_VERSION must look like v25.0")
        return value.strip()

    @field_validator("whatsapp_api_base")
    @classmethod
    def _api_base(cls, value: str) -> str:
        return value.strip().rstrip("/")

    @model_validator(mode="after")
    def _require_auth_config(self) -> "Settings":
        if not self.supabase_jwt_secret and not self.supabase_url:
            raise ValueError("Configure SUPABASE_JWT_SECRET and/or SUPABASE_URL to verify tokens")
        if self.app_env == "production" and self.calendar_provider == "mock":
            raise ValueError("CALENDAR_PROVIDER=mock is not allowed in production")
        if self.messaging_provider == "whatsapp_cloud" and self.is_production:
            missing = [
                name
                for name, value in (
                    ("WHATSAPP_ACCESS_TOKEN", self.whatsapp_access_token),
                    ("WHATSAPP_APP_SECRET", self.whatsapp_app_secret),
                    ("WHATSAPP_VERIFY_TOKEN", self.whatsapp_verify_token),
                )
                if value is None
            ]
            if missing:
                raise ValueError(f"MESSAGING_PROVIDER=whatsapp_cloud requires {', '.join(missing)}")
            if not self.whatsapp_api_base.startswith("https://"):
                raise ValueError("WHATSAPP_API_BASE must be https in production")
        if (self.exotel_verify_with_api or self.exotel_reconcile_calls) and not (
            self.exotel_api_key and self.exotel_api_token and self.exotel_account_sid
        ):
            raise ValueError(
                "EXOTEL_VERIFY_WITH_API / EXOTEL_RECONCILE_CALLS need EXOTEL_API_KEY, EXOTEL_API_TOKEN and EXOTEL_ACCOUNT_SID"
            )
        if self.is_production and self.razorpay_configured:
            if self.razorpay_webhook_secret is None:
                raise ValueError("RAZORPAY_WEBHOOK_SECRET is required when Razorpay keys are set")
            if not self.razorpay_api_base.startswith("https://"):
                raise ValueError("RAZORPAY_API_BASE must be https in production")
        if self.is_production and not self.billing_enforced:
            raise ValueError("BILLING_ENFORCED must be true in production")
        if self.is_production:
            if self.telephony_mock_secret is not None:
                raise ValueError("TELEPHONY_MOCK_SECRET must not be set in production")
            if self.exotel_webhook_token is not None and (
                len(self.exotel_webhook_token.get_secret_value()) < 24
            ):
                raise ValueError(
                    "EXOTEL_WEBHOOK_TOKEN must be at least 24 characters in production"
                )
            if (
                self.exotel_verify_with_api or self.exotel_reconcile_calls
            ) and not self.exotel_api_subdomain.endswith(".exotel.com"):
                raise ValueError("EXOTEL_API_SUBDOMAIN must be an exotel.com host in production")
        if self.app_env == "production" and "*" in self.cors_origins:
            raise ValueError("CORS_ORIGINS must not contain '*' in production")
        return self

    @property
    def razorpay_configured(self) -> bool:
        return self.razorpay_key_id is not None and self.razorpay_key_secret is not None

    def razorpay_plan_id(self, env_name: str) -> str | None:
        """The Razorpay plan id for a plan's env var name (see app/billing/plans.py)."""
        value = getattr(self, env_name.lower(), None)
        return value if isinstance(value, str) and value.strip() else None

    @property
    def exotel_configured(self) -> bool:
        return self.exotel_webhook_token is not None

    @property
    def whatsapp_configured(self) -> bool:
        return all(
            v is not None
            for v in (
                self.whatsapp_access_token,
                self.whatsapp_app_secret,
                self.whatsapp_verify_token,
            )
        )

    @property
    def telephony_number_approval_required(self) -> bool:
        if self.telephony_number_approval is not None:
            return self.telephony_number_approval
        return self.is_production

    @property
    def whatsapp_channel_approval_required(self) -> bool:
        if self.whatsapp_channel_approval is not None:
            return self.whatsapp_channel_approval
        return self.is_production

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"

    @property
    def sqlalchemy_url(self) -> URL:
        """Database URL normalised for SQLAlchemy's asyncpg driver.

        Accepts the plain ``postgresql://`` string Supabase hands out. ``sslmode`` (libpq
        syntax) is not understood by asyncpg, so it is stripped here and mapped to the
        ``ssl`` connect argument in :mod:`app.db.session`.
        """
        url = make_url(self.database_url)
        query = {k: v for k, v in url.query.items() if k != "sslmode"}
        return url.set(drivername="postgresql+asyncpg", query=query)

    @property
    def database_ssl(self) -> str | None:
        mode = make_url(self.database_url).query.get("sslmode")
        return None if mode in (None, "disable") else "require"


@lru_cache
def get_settings() -> Settings:
    return Settings()
