"""Calendar connection: Google OAuth (real) and a development mock."""

import logging
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from fastapi.responses import RedirectResponse
from sqlalchemy import select

from app.api.billing_deps import requires_feature
from app.api.deps import ADMIN_TENANT, SessionDep, SettingsDep, TenantDep
from app.billing.plans import Feature
from app.core.crypto import CryptoError, encrypt_text, seal, unseal
from app.core.errors import AppError
from app.db.models import CalendarConnection
from app.integrations.calendar import google
from app.integrations.calendar.base import CalendarError
from app.integrations.calendar.factory import (
    CalendarProviderFactory,
    get_calendar_factory,
)
from app.schemas.scheduling import CalendarStatusOut, ConnectUrlOut

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/integrations", tags=["integrations"])

STATE_TTL_SECONDS = 600
FactoryDep = Annotated[CalendarProviderFactory, Depends(get_calendar_factory)]


def _google_ready(settings: SettingsDep) -> bool:
    return bool(
        settings.google_client_id and settings.google_client_secret and settings.encryption_key
    )


def _connection_state(conn: CalendarConnection | None) -> str:
    if conn is None:
        return "not_connected"
    if conn.status == "active":
        return "connected"
    if conn.status == "revoked":
        return "reconnect_required"
    return "error"


def _status_out(conn: CalendarConnection | None, settings: SettingsDep) -> CalendarStatusOut:
    return CalendarStatusOut(
        connected=conn is not None and conn.status == "active",
        provider=conn.provider if conn else None,
        account_email=conn.account_email if conn else None,
        calendar_id=conn.calendar_id if conn else None,
        status=conn.status if conn else None,
        connection_state=_connection_state(conn),
        last_error=conn.last_error if conn else None,
        google_configured=_google_ready(settings),
        mock_available=not settings.is_production and settings.calendar_provider == "mock",
        configured_provider=settings.calendar_provider,
    )


async def _connection(session: SessionDep, business_id: object) -> CalendarConnection | None:
    result: CalendarConnection | None = await session.scalar(
        select(CalendarConnection).where(CalendarConnection.business_id == business_id)
    )
    return result


@router.get("/calendar", response_model=CalendarStatusOut)
async def calendar_status(
    tenant: TenantDep, session: SessionDep, settings: SettingsDep
) -> CalendarStatusOut:
    conn = await _connection(session, tenant.business_id)
    return _status_out(conn, settings)


@router.post(
    "/google/connect",
    response_model=ConnectUrlOut,
    dependencies=[Depends(requires_feature(Feature.CALENDAR_BOOKING))],
)
async def google_connect(
    tenant: ADMIN_TENANT,
    settings: SettingsDep,
    return_to: Annotated[str, Query(max_length=20)] = "settings",
) -> ConnectUrlOut:
    """Start the Google consent flow. The browser is sent to the returned URL.

    ``return_to`` only picks which of our own pages the callback sends the browser back to
    (validated against a fixed allow-list, never used as a raw URL) - so onboarding can bring
    the user straight back to the wizard instead of dropping them on Settings.
    """
    if not _google_ready(settings):
        raise AppError(
            503, "google_not_configured", "Google Calendar is not configured on the server"
        )
    assert settings.google_client_id  # noqa: S101 - guarded by _google_ready
    page = return_to if return_to in ("settings", "onboarding") else "settings"
    state = seal({"b": str(tenant.business_id), "u": str(tenant.user.id), "r": page})
    url = google.build_auth_url(
        client_id=settings.google_client_id, redirect_uri=settings.google_redirect_uri, state=state
    )
    return ConnectUrlOut(url=url)


@router.get("/google/callback", include_in_schema=False)
async def google_callback(
    session: SessionDep,
    settings: SettingsDep,
    code: Annotated[str | None, Query(max_length=2048)] = None,
    state: Annotated[str | None, Query(max_length=4096)] = None,
    error: Annotated[str | None, Query(max_length=200)] = None,
) -> RedirectResponse:
    """Google redirects the browser here. Public route: trust comes from the sealed ``state``
    we issued (tamper-proof, expires in 10 minutes), never from the request itself."""
    default_base = f"{settings.frontend_url.rstrip('/')}/settings"
    if error or not code or not state or not _google_ready(settings):
        return RedirectResponse(f"{default_base}?calendar=error", status_code=302)
    try:
        claims = unseal(state, ttl_seconds=STATE_TTL_SECONDS)
        business_id = claims["b"]
    except (CryptoError, KeyError):
        logger.warning("google_callback_bad_state")
        return RedirectResponse(f"{default_base}?calendar=error", status_code=302)
    page = claims.get("r") if claims.get("r") in ("settings", "onboarding") else "settings"
    base = f"{settings.frontend_url.rstrip('/')}/{page}"
    assert settings.google_client_id and settings.google_client_secret  # noqa: S101
    try:
        refresh, email = await google.exchange_code(
            code=code,
            client_id=settings.google_client_id,
            client_secret=settings.google_client_secret.get_secret_value(),
            redirect_uri=settings.google_redirect_uri,
        )
    except CalendarError as exc:
        logger.warning("google_code_exchange_failed", extra={"kind": exc.kind})
        return RedirectResponse(f"{base}?calendar=error", status_code=302)

    import uuid

    conn = await _connection(session, uuid.UUID(business_id))
    encrypted = encrypt_text(refresh)
    if conn is None:
        conn = CalendarConnection(business_id=uuid.UUID(business_id))
        session.add(conn)
    conn.provider, conn.calendar_id = "google", "primary"
    conn.refresh_token_encrypted, conn.account_email = encrypted, email
    conn.status, conn.last_error = "active", None
    await session.commit()
    logger.info("calendar_connected", extra={"business_id": business_id, "provider": "google"})
    return RedirectResponse(f"{base}?calendar=connected", status_code=302)


@router.delete("/calendar", status_code=204)
async def disconnect_calendar(tenant: ADMIN_TENANT, session: SessionDep) -> None:
    """Disconnect the calendar. Existing appointments stay; new bookings need a connection."""
    conn = await _connection(session, tenant.business_id)
    if conn is not None:
        await session.delete(conn)
        await session.commit()


@router.post(
    "/calendar/connect-mock",
    response_model=CalendarStatusOut,
    dependencies=[Depends(requires_feature(Feature.CALENDAR_BOOKING))],
)
async def connect_mock(
    tenant: ADMIN_TENANT, session: SessionDep, settings: SettingsDep
) -> CalendarStatusOut:
    """Development only: connect the in-memory mock calendar (CALENDAR_PROVIDER=mock)."""
    if settings.is_production or settings.calendar_provider != "mock":
        raise AppError(404, "not_found", "Not found")
    conn = await _connection(session, tenant.business_id)
    if conn is None:
        conn = CalendarConnection(business_id=tenant.business_id)
        session.add(conn)
    conn.provider, conn.calendar_id, conn.account_email = (
        "mock",
        "mock-calendar",
        "mock@calendar.local",
    )
    conn.refresh_token_encrypted, conn.status, conn.last_error = None, "active", None
    await session.commit()
    return await calendar_status(tenant, session, settings)
