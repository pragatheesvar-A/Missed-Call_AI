"""In-memory calendar for automated tests and offline development (CALENDAR_PROVIDER=mock).

It behaves like a calendar: created events block time, creating an existing id is idempotent,
deleting a missing event succeeds. Failures can be injected per operation to test error handling.
"""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from app.integrations.calendar.base import BusyInterval, CalendarError, CalendarEvent


@dataclass
class StoredEvent:
    id: str
    summary: str
    description: str
    location: str | None
    start: datetime
    end: datetime
    timezone: str


@dataclass
class MockCalendarProvider:
    events: dict[tuple[str, str], StoredEvent] = field(default_factory=dict)
    external_busy: list[BusyInterval] = field(default_factory=list)
    calls: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
    _failures: dict[str, list[CalendarError]] = field(default_factory=dict)

    # ---- test controls -----------------------------------------------------------------------
    def fail_next(self, operation: str, error: CalendarError | None = None, times: int = 1) -> None:
        """Make the next ``times`` calls to ``operation`` (list_busy/create/update/delete) fail."""
        err = error or CalendarError("simulated outage", kind="api_error", retryable=True)
        self._failures.setdefault(operation, []).extend([err] * times)

    def add_external_event(self, start: datetime, end: datetime) -> None:
        """An event that exists in the calendar but was not created by this system."""
        self.external_busy.append(BusyInterval(start, end))

    def calls_to(self, operation: str) -> list[dict[str, Any]]:
        return [kwargs for op, kwargs in self.calls if op == operation]

    def _enter(self, operation: str, **kwargs: Any) -> None:
        self.calls.append((operation, kwargs))
        queue = self._failures.get(operation)
        if queue:
            raise queue.pop(0)

    # ---- CalendarProvider ---------------------------------------------------------------------
    async def list_busy(
        self, *, calendar_id: str, start: datetime, end: datetime, tz: str
    ) -> list[BusyInterval]:
        self._enter("list_busy", calendar_id=calendar_id, start=start, end=end)
        busy = [b for b in self.external_busy if b.start < end and b.end > start]
        for (cal, _), event in self.events.items():
            if cal == calendar_id and event.start < end and event.end > start:
                busy.append(BusyInterval(event.start, event.end, event.id))
        return busy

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
        self._enter("create", calendar_id=calendar_id, event_id=event_id, start=start, end=end)
        key = (calendar_id, event_id)
        if key not in self.events:
            self.events[key] = StoredEvent(
                event_id, summary, description, location, start, end, timezone
            )
        return CalendarEvent(event_id, f"https://calendar.mock/{event_id}")

    async def update_event(
        self, *, calendar_id: str, event_id: str, start: datetime, end: datetime, timezone: str
    ) -> CalendarEvent:
        self._enter("update", calendar_id=calendar_id, event_id=event_id, start=start, end=end)
        event = self.events.get((calendar_id, event_id))
        if event is None:
            raise CalendarError("event not found", kind="not_found")
        event.start, event.end, event.timezone = start, end, timezone
        return CalendarEvent(event_id, f"https://calendar.mock/{event_id}")

    async def delete_event(self, *, calendar_id: str, event_id: str) -> None:
        self._enter("delete", calendar_id=calendar_id, event_id=event_id)
        self.events.pop((calendar_id, event_id), None)

    async def ping(self, *, calendar_id: str) -> None:
        self._enter("ping", calendar_id=calendar_id)


# One shared calendar for CALENDAR_PROVIDER=mock (development): state lives for the process.
SHARED_MOCK = MockCalendarProvider()
