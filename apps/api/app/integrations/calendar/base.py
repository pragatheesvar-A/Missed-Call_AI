"""Provider-neutral calendar interface. Implementations: Google (real) and an in-memory mock."""

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol


@dataclass(frozen=True)
class BusyInterval:
    start: datetime  # timezone-aware
    end: datetime
    event_id: str | None = None  # lets a reschedule ignore the appointment's own event


@dataclass(frozen=True)
class CalendarEvent:
    id: str
    html_link: str | None = None


class CalendarError(Exception):
    """A calendar operation failed. ``kind`` is stable and safe to log or store.

    kinds: not_configured, auth_revoked, forbidden, not_found, rate_limited, timeout,
           connection, api_error
    """

    def __init__(self, message: str, *, kind: str = "api_error", retryable: bool = False) -> None:
        super().__init__(message)
        self.kind = kind
        self.retryable = retryable


class CalendarProvider(Protocol):
    async def list_busy(
        self, *, calendar_id: str, start: datetime, end: datetime, tz: str
    ) -> list[BusyInterval]:
        """Blocking events in [start, end). Free/transparent, cancelled and declined events are skipped."""
        ...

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
        """Idempotent on ``event_id``: creating the same id twice returns the existing event."""
        ...

    async def update_event(
        self, *, calendar_id: str, event_id: str, start: datetime, end: datetime, timezone: str
    ) -> CalendarEvent: ...

    async def delete_event(self, *, calendar_id: str, event_id: str) -> None:
        """Deleting an event that no longer exists is not an error."""
        ...

    async def ping(self, *, calendar_id: str) -> None:
        """Verify we can reach this calendar; raise CalendarError on failure."""
        ...
