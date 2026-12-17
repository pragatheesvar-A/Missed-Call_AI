"""Google Calendar adapter (REST v3) and the OAuth helpers. Backend-only; credentials from env.

Event ids are chosen by us (the appointment id), which makes creation idempotent: if a retry finds
the id already exists (HTTP 409) it is treated as success. Availability is read with events.list
rather than freeBusy so a reschedule can ignore the appointment's own event.
"""

import asyncio
import base64
import json
import logging
import time
from datetime import UTC, date, datetime, timedelta
from datetime import time as dtime
from typing import Any
from urllib.parse import quote, urlencode
from zoneinfo import ZoneInfo

import httpx

from app.integrations.calendar.base import BusyInterval, CalendarError, CalendarEvent

logger = logging.getLogger(__name__)

API = "https://www.googleapis.com/calendar/v3"
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"  # noqa: S105 - a URL, not a credential
SCOPES = "openid email https://www.googleapis.com/auth/calendar.events"
_RATE_REASONS = {
    "rateLimitExceeded",
    "userRateLimitExceeded",
    "quotaExceeded",
    "dailyLimitExceeded",
}


def build_auth_url(*, client_id: str, redirect_uri: str, state: str) -> str:
    query = urlencode(
        {
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": SCOPES,
            "access_type": "offline",  # we need a refresh token
            "prompt": "consent",  # ...and Google only returns one on consent
            "include_granted_scopes": "true",
            "state": state,
        }
    )
    return f"{AUTH_URL}?{query}"


def _email_from_id_token(id_token: str | None) -> str | None:
    """The token came straight from Google's token endpoint over TLS; we only read the email claim."""
    if not id_token:
        return None
    try:
        payload = id_token.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        email = claims.get("email")
        return str(email) if email else None
    except (IndexError, ValueError):
        return None


async def exchange_code(
    *,
    code: str,
    client_id: str,
    client_secret: str,
    redirect_uri: str,
    http: httpx.AsyncClient | None = None,
) -> tuple[str, str | None]:
    """Trade an authorization code for ``(refresh_token, account_email)``."""
    own = http is None
    client = http or httpx.AsyncClient(timeout=10)
    try:
        response = await client.post(
            TOKEN_URL,
            data={
                "code": code,
                "client_id": client_id,
                "client_secret": client_secret,
                "redirect_uri": redirect_uri,
                "grant_type": "authorization_code",
            },
        )
    except httpx.TimeoutException as exc:
        raise CalendarError("Google timed out", kind="timeout", retryable=True) from exc
    except httpx.HTTPError as exc:
        raise CalendarError("Cannot reach Google", kind="connection", retryable=True) from exc
    finally:
        if own:
            await client.aclose()
    if response.status_code != 200:
        raise CalendarError("Google rejected the authorization code", kind="auth_revoked")
    body = response.json()
    refresh = body.get("refresh_token")
    if not refresh:
        raise CalendarError("Google returned no refresh token", kind="auth_revoked")
    return str(refresh), _email_from_id_token(body.get("id_token"))


def _parse_dt(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _local(dt: datetime, tz: str) -> dict[str, str]:
    return {"dateTime": dt.astimezone(ZoneInfo(tz)).isoformat(), "timeZone": tz}


def _events_path(calendar_id: str, event_id: str | None = None) -> str:
    """Encode calendar/event ids so an email calendar id cannot break the path."""
    path = f"/calendars/{quote(calendar_id, safe='')}/events"
    return f"{path}/{quote(event_id, safe='')}" if event_id else path


class GoogleCalendarProvider:
    def __init__(
        self,
        *,
        client_id: str,
        client_secret: str,
        refresh_token: str,
        http: httpx.AsyncClient | None = None,
        timeout: float = 10.0,
    ) -> None:
        self._client_id = client_id
        self._client_secret = client_secret
        self._refresh_token = refresh_token
        self._http = http or httpx.AsyncClient(timeout=timeout)
        self._access: tuple[str, float] | None = None
        self._rotated_refresh: str | None = None

    def consume_rotated_refresh(self) -> str | None:
        """Google may issue a new refresh token; the caller must encrypt and store it."""
        token, self._rotated_refresh = self._rotated_refresh, None
        return token

    # ---- auth -----------------------------------------------------------------------------------
    async def _access_token(self, *, force: bool = False) -> str:
        if not force and self._access and self._access[1] > time.monotonic() + 30:
            return self._access[0]
        try:
            response = await self._http.post(
                TOKEN_URL,
                data={
                    "client_id": self._client_id,
                    "client_secret": self._client_secret,
                    "refresh_token": self._refresh_token,
                    "grant_type": "refresh_token",
                },
            )
        except httpx.TimeoutException as exc:
            raise CalendarError("Google timed out", kind="timeout", retryable=True) from exc
        except httpx.HTTPError as exc:
            raise CalendarError("Cannot reach Google", kind="connection", retryable=True) from exc
        if response.status_code in (400, 401):
            raise CalendarError("Calendar access was revoked or expired", kind="auth_revoked")
        if response.status_code != 200:
            raise CalendarError(
                f"Google token error {response.status_code}",
                kind="api_error",
                retryable=response.status_code >= 500,
            )
        body = response.json()
        rotated = body.get("refresh_token")
        if rotated:
            self._refresh_token = str(rotated)
            self._rotated_refresh = str(rotated)
        self._access = (body["access_token"], time.monotonic() + int(body.get("expires_in", 3600)))
        return self._access[0]

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        body: dict[str, Any] | None = None,
    ) -> httpx.Response:
        refreshed = False
        for attempt in range(2):
            token = await self._access_token(force=refreshed)
            try:
                response = await self._http.request(
                    method,
                    f"{API}{path}",
                    params=params,
                    json=body,
                    headers={"Authorization": f"Bearer {token}"},
                )
            except httpx.TimeoutException as exc:
                if attempt == 0:
                    await asyncio.sleep(0.2)
                    continue
                raise CalendarError(
                    "Google Calendar timed out", kind="timeout", retryable=True
                ) from exc
            except httpx.HTTPError as exc:
                if attempt == 0:
                    await asyncio.sleep(0.2)
                    continue
                raise CalendarError(
                    "Cannot reach Google Calendar", kind="connection", retryable=True
                ) from exc

            if response.status_code == 401 and not refreshed:
                refreshed = True  # stale access token: refresh once and retry
                continue
            if (response.status_code == 429 or response.status_code >= 500) and attempt == 0:
                await asyncio.sleep(0.2)
                continue
            return response
        raise CalendarError("Google Calendar unavailable", kind="api_error", retryable=True)

    @staticmethod
    def _raise_for(response: httpx.Response) -> None:
        code = response.status_code
        if code < 400:
            return
        reason = ""
        try:
            payload = response.json()
            error = payload.get("error") if isinstance(payload, dict) else None
            errors = error.get("errors", []) if isinstance(error, dict) else []
            first = errors[0] if errors and isinstance(errors[0], dict) else {}
            reason = str(first.get("reason", ""))
        except ValueError:
            pass
        logger.warning("google_calendar_error", extra={"status": code, "reason": reason})
        if code == 401:
            raise CalendarError("Calendar access was revoked", kind="auth_revoked")
        if (code == 403 and reason in _RATE_REASONS) or code == 429:
            raise CalendarError("Google Calendar rate limit", kind="rate_limited", retryable=True)
        if code == 403:
            raise CalendarError("Calendar permission denied", kind="forbidden")
        if code in (404, 410):
            raise CalendarError("Calendar or event not found", kind="not_found")
        raise CalendarError(
            f"Google Calendar error {code}", kind="api_error", retryable=code >= 500
        )

    # ---- CalendarProvider -------------------------------------------------------------------------
    async def list_busy(
        self, *, calendar_id: str, start: datetime, end: datetime, tz: str
    ) -> list[BusyInterval]:
        zone = ZoneInfo(tz)
        busy: list[BusyInterval] = []
        page: str | None = None
        for _ in range(5):
            params: dict[str, Any] = {
                "timeMin": start.astimezone(UTC).isoformat(),
                "timeMax": end.astimezone(UTC).isoformat(),
                "singleEvents": "true",
                "orderBy": "startTime",
                "maxResults": 250,
            }
            if page:
                params["pageToken"] = page
            response = await self._request("GET", _events_path(calendar_id), params=params)
            self._raise_for(response)
            body = response.json()
            for item in body.get("items", []):
                interval = self._busy_from(item, zone)
                if interval is not None:
                    busy.append(interval)
            page = body.get("nextPageToken")
            if not page:
                break
        return busy

    @staticmethod
    def _busy_from(item: dict[str, Any], zone: ZoneInfo) -> BusyInterval | None:
        if item.get("status") == "cancelled" or item.get("transparency") == "transparent":
            return None
        for attendee in item.get("attendees", []):
            if attendee.get("self") and attendee.get("responseStatus") == "declined":
                return None
        start, end = item.get("start", {}), item.get("end", {})
        if "dateTime" in start and "dateTime" in end:
            return BusyInterval(
                _parse_dt(start["dateTime"]), _parse_dt(end["dateTime"]), item.get("id")
            )
        if "date" in start and "date" in end:  # all-day event: blocks whole local days
            first = date.fromisoformat(start["date"])
            last = date.fromisoformat(end["date"])  # exclusive
            return BusyInterval(
                datetime.combine(first, dtime.min, tzinfo=zone).astimezone(UTC),
                datetime.combine(last, dtime.min, tzinfo=zone).astimezone(UTC)
                if last > first
                else datetime.combine(first + timedelta(days=1), dtime.min, tzinfo=zone).astimezone(
                    UTC
                ),
                item.get("id"),
            )
        return None

    async def ping(self, *, calendar_id: str) -> None:
        """Prove we can read this calendar without returning event details."""
        response = await self._request(
            "GET",
            _events_path(calendar_id),
            params={"maxResults": 1, "singleEvents": "true"},
        )
        self._raise_for(response)

    async def create_event(
        self,
        *,
        calendar_id: str,
        event_id: str,
        summary: str,
        description: str,
        location: str | None,
        start: datetime,
        end: datetime,
        timezone: str,
    ) -> CalendarEvent:
        body: dict[str, Any] = {
            "id": event_id,
            "summary": summary,
            "description": description,
            "start": _local(start, timezone),
            "end": _local(end, timezone),
            "extendedProperties": {"private": {"missedcall_appointment_id": event_id}},
        }
        if location:
            body["location"] = location
        response = await self._request("POST", _events_path(calendar_id), body=body)
        if response.status_code == 409:  # our id already exists: an earlier attempt succeeded
            existing = await self._request("GET", _events_path(calendar_id, event_id))
            self._raise_for(existing)
            return CalendarEvent(event_id, existing.json().get("htmlLink"))
        self._raise_for(response)
        return CalendarEvent(
            str(response.json().get("id", event_id)), response.json().get("htmlLink")
        )

    async def update_event(
        self, *, calendar_id: str, event_id: str, start: datetime, end: datetime, timezone: str
    ) -> CalendarEvent:
        response = await self._request(
            "PATCH",
            _events_path(calendar_id, event_id),
            body={"start": _local(start, timezone), "end": _local(end, timezone)},
        )
        self._raise_for(response)
        return CalendarEvent(event_id, response.json().get("htmlLink"))

    async def delete_event(self, *, calendar_id: str, event_id: str) -> None:
        response = await self._request("DELETE", _events_path(calendar_id, event_id))
        if response.status_code in (404, 410):
            return  # already gone
        self._raise_for(response)
