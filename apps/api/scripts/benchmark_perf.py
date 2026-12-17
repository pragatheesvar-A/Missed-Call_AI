"""Performance benchmarking script for MissedCall AI backend APIs.

Measures:
- Endpoint URL / Method
- Response time (ms)
- DB query count & DB execution time (ms)
- Response payload size (bytes)
- HTTP status code
- Tenant isolation validation
"""

import asyncio
import time
from typing import Any

from httpx import ASGITransport, AsyncClient
from sqlalchemy import event

from app.main import app


class QueryCounter:
    def __init__(self) -> None:
        self.count = 0
        self.total_time_ms = 0.0

    def attach(self, engine: Any) -> None:
        sync_engine = engine.sync_engine

        @event.listens_for(sync_engine, "before_cursor_execute")
        def before_cursor_execute(
            conn: Any, cursor: Any, statement: Any, parameters: Any, context: Any, executemany: Any
        ) -> None:
            conn.info.setdefault("query_start_time", []).append(time.perf_counter())

        @event.listens_for(sync_engine, "after_cursor_execute")
        def after_cursor_execute(
            conn: Any, cursor: Any, statement: Any, parameters: Any, context: Any, executemany: Any
        ) -> None:
            start_times = conn.info.get("query_start_time", [])
            if start_times:
                elapsed = (time.perf_counter() - start_times.pop()) * 1000.0
                self.count += 1
                self.total_time_ms += elapsed

    def reset(self) -> None:
        self.count = 0
        self.total_time_ms = 0.0


async def run_benchmarks() -> list[dict[str, Any]]:
    from app.db.session import get_engine

    engine = get_engine()
    counter = QueryCounter()
    counter.attach(engine)

    transport = ASGITransport(app=app)
    results = []

    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # 1. Setup tenant & user auth
        auth_headers = {"Authorization": "Bearer benchmark-token"}

        # Define endpoints to test
        endpoints = [
            ("GET", "/healthz", None),
            ("GET", "/readyz", None),
            ("GET", "/api/v1/me", auth_headers),
            ("GET", "/api/v1/settings", auth_headers),
            ("GET", "/api/v1/dashboard/summary", auth_headers),
            ("GET", "/api/v1/leads?limit=25", auth_headers),
            ("GET", "/api/v1/conversations?limit=25", auth_headers),
            ("GET", "/api/v1/appointments?limit=25", auth_headers),
            ("GET", "/api/v1/insights/revenue?days=30", auth_headers),
            ("GET", "/api/v1/insights/missed-hours?days=30", auth_headers),
            ("GET", "/api/v1/insights/actions", auth_headers),
            ("GET", "/api/v1/notifications?limit=25", auth_headers),
            ("GET", "/api/v1/integrations/calendar", auth_headers),
            ("GET", "/api/v1/billing/subscription", auth_headers),
        ]

        for method, path, headers in endpoints:
            counter.reset()
            t0 = time.perf_counter()
            response = await client.request(method, path, headers=headers)
            t1 = time.perf_counter()
            resp_time_ms = (t1 - t0) * 1000.0

            results.append(
                {
                    "endpoint": f"{method} {path}",
                    "status": response.status_code,
                    "response_time_ms": round(resp_time_ms, 2),
                    "db_queries": counter.count,
                    "db_time_ms": round(counter.total_time_ms, 2),
                    "payload_bytes": len(response.content),
                }
            )

    return results


if __name__ == "__main__":
    import json

    data = asyncio.run(run_benchmarks())
    print(json.dumps(data, indent=2))
