"""Integration test benchmark suite for API latency, DB query counts, and response size."""

import logging
import time
from typing import Any

import pytest
from sqlalchemy import event

logger = logging.getLogger(__name__)


class QueryCounter:
    def __init__(self) -> None:
        self.count = 0
        self.total_time_ms = 0.0

    def attach(self, engine: Any) -> None:
        sync_engine = engine.sync_engine

        @event.listens_for(sync_engine, "before_cursor_execute")
        def before_cursor_execute(conn, cursor, statement, parameters, context, executemany):
            conn.info.setdefault("query_start_time", []).append(time.perf_counter())

        @event.listens_for(sync_engine, "after_cursor_execute")
        def after_cursor_execute(conn, cursor, statement, parameters, context, executemany):
            starts = conn.info.get("query_start_time", [])
            if starts:
                elapsed = (time.perf_counter() - starts.pop()) * 1000.0
                self.count += 1
                self.total_time_ms += elapsed

    def reset(self) -> None:
        self.count = 0
        self.total_time_ms = 0.0


@pytest.fixture
async def benchmark_biz(make_user, onboard):
    owner = await make_user("owner")
    biz = await onboard(owner, "Benchmark Air Conditioning")
    return owner, biz


async def test_api_performance_baseline(client, benchmark_biz, engine) -> None:
    owner, business = benchmark_biz
    counter = QueryCounter()
    counter.attach(engine)

    endpoints = [
        ("GET", "/healthz", None),
        ("GET", "/readyz", None),
        ("GET", "/api/v1/me", owner.headers),
        ("GET", "/api/v1/settings", owner.headers),
        ("GET", "/api/v1/dashboard/summary", owner.headers),
        ("GET", "/api/v1/leads?limit=25", owner.headers),
        ("GET", "/api/v1/conversations?limit=25", owner.headers),
        ("GET", "/api/v1/appointments?limit=25", owner.headers),
        ("GET", "/api/v1/insights/revenue?days=30", owner.headers),
        ("GET", "/api/v1/insights/missed-hours?days=30", owner.headers),
        ("GET", "/api/v1/insights/actions", owner.headers),
        ("GET", "/api/v1/notifications?limit=25", owner.headers),
        ("GET", "/api/v1/integrations/calendar", owner.headers),
        ("GET", "/api/v1/billing/subscription", owner.headers),
    ]

    metrics = []
    for method, path, headers in endpoints:
        counter.reset()
        t0 = time.perf_counter()
        resp = await client.request(method, path, headers=headers)
        t1 = time.perf_counter()
        duration_ms = (t1 - t0) * 1000.0

        assert resp.status_code == 200, f"Failed {method} {path}: {resp.status_code} {resp.text}"
        metrics.append(
            {
                "endpoint": f"{method} {path}",
                "status": resp.status_code,
                "response_time_ms": round(duration_ms, 2),
                "db_queries": counter.count,
                "db_time_ms": round(counter.total_time_ms, 2),
                "payload_bytes": len(resp.content),
            }
        )

    print("\n--- PERFORMANCE BASELINE RESULTS ---")
    for m in metrics:
        print(
            f"{m['endpoint']:<40} | Status: {m['status']} | Total: {m['response_time_ms']:>6.2f} ms | "
            f"DB Queries: {m['db_queries']:>2} | DB Time: {m['db_time_ms']:>6.2f} ms | Bytes: {m['payload_bytes']:>5}"
        )
