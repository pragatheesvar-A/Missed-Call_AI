"""Query-performance check: builds a throwaway database, loads realistic volume, and times the queries
the app runs most. It never touches your real data.

    python -m scripts.perf_check                       # local Supabase Postgres on :56322
    python -m scripts.perf_check --admin-dsn postgresql://postgres:postgres@127.0.0.1:56322/postgres

Volume: 21 businesses; the largest has 20,000 leads/customers/conversations and 100,000 messages; the
others 1,000 leads each; 50,000 webhook-ledger rows. That is far more than one small business will
generate, so a pass here means the indexes are doing their job, not that you will never need to look again.
Exit code 1 if a query is slower than the budget or scans a big table sequentially (except the accepted
free-text search, which is business-scoped).
"""

# The SQL below interpolates only the module-level constant BIG; there is no external input in this script.
# ruff: noqa: S608

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

import asyncpg

ROOT = Path(__file__).resolve().parents[3]
MIGRATIONS = sorted((ROOT / "supabase" / "migrations").glob("*.sql"))
STUB = ROOT / "apps" / "api" / "tests" / "sql" / "00_supabase_stub.sql"
DB = "missedcall_perf_test"
BUDGET_MS = 50.0

SEED = """
insert into public.businesses (id, name, industry)
select ('00000000-0000-0000-0000-' || lpad(n::text, 12, '0'))::uuid, 'Biz ' || n, 'ac_service'
from generate_series(0, 20) n;

-- 20,000 customers for business 0, 1,000 for each other business.
insert into public.customers (id, business_id, phone, name)
select gen_random_uuid(), ('00000000-0000-0000-0000-' || lpad(b::text, 12, '0'))::uuid,
       '+9198' || lpad((b * 100000 + n)::text, 8, '0'),
       (array['Sharma','Rao','Iyer','Khan','Singh','Patel','Nair'])[1 + (n % 7)] || ' ' || n
from generate_series(0, 20) b, lateral generate_series(1, case when b = 0 then 20000 else 1000 end) n;

insert into public.leads (business_id, customer_id, status, service_type, location, created_at)
select c.business_id, c.id,
       (array['new','contacted','engaged','qualified','booked','completed','lost'])[1 + (random() * 6)::int],
       (array['AC repair','AC service','Gas refill','Installation'])[1 + (random() * 3)::int],
       (array['Indiranagar','Koramangala','Whitefield','HSR Layout'])[1 + (random() * 3)::int],
       now() - (random() * interval '365 days')
from public.customers c;

insert into public.conversations (business_id, lead_id, customer_id, last_message_at)
select l.business_id, l.id, l.customer_id, l.created_at from public.leads l;

-- 5 messages per conversation for business 0 (100,000), 2 for the others.
insert into public.messages (business_id, conversation_id, direction, sender_type, body, status, created_at)
select c.business_id, c.id,
       case when m % 2 = 1 then 'inbound' else 'outbound' end,
       case when m % 2 = 1 then 'customer' else 'ai' end,
       'message ' || m, case when m % 2 = 1 then 'received' else 'sent' end,
       c.last_message_at + (m || ' minutes')::interval
from public.conversations c, lateral generate_series(1, case when c.business_id = '00000000-0000-0000-0000-000000000000' then 5 else 2 end) m;

-- A few queued outbound messages waiting for the delivery worker.
insert into public.messages (business_id, conversation_id, direction, sender_type, body, status, next_attempt_at)
select c.business_id, c.id, 'outbound', 'ai', 'queued', 'queued', now() - interval '1 minute'
from public.conversations c limit 50;

insert into public.webhook_events (provider, event_type, external_id, payload, signature_valid)
select 'whatsapp_cloud', 'message', 'wamid.' || n, '{}'::jsonb, true from generate_series(1, 50000) n;

analyze;
"""

BIG = "'00000000-0000-0000-0000-000000000000'"
QUERIES: list[tuple[str, str, bool]] = [
    # (name, sql, accepted_seq_scan). The two aggregates read every lead of one tenant by nature; their cost is
    # bounded by that tenant's size (about 3-4 ms at 20,000 leads), so a sequential scan there is accepted.
    (
        "lead list, newest first (page 1)",
        f"select l.*, c.* from public.leads l join public.customers c on c.id = l.customer_id "
        f"where l.business_id = {BIG} order by l.created_at desc, l.id limit 25",
        False,
    ),
    (
        "lead list filtered by status",
        f"select l.* from public.leads l where l.business_id = {BIG} and l.status = 'new' "
        f"order by l.created_at desc, l.id limit 25",
        False,
    ),
    (
        "lead count for pagination",
        f"select count(l.id) from public.leads l where l.business_id = {BIG}",
        True,
    ),
    (
        "dashboard: leads per status",
        f"select status, count(*) from public.leads where business_id = {BIG} group by status",
        True,
    ),
    (
        "lead free-text search (business-scoped ILIKE)",
        f"select l.id from public.leads l join public.customers c on c.id = l.customer_id "
        f"where l.business_id = {BIG} and (l.customer_name ilike '%sharma%' or l.service_type ilike '%sharma%' "
        f"or l.location ilike '%sharma%' or c.name ilike '%sharma%' or c.phone ilike '%sharma%') "
        f"order by l.created_at desc limit 25",
        True,
    ),
    (
        "inbox: conversations by last message",
        f"select * from public.conversations where business_id = {BIG} "
        f"order by last_message_at desc nulls last limit 25",
        False,
    ),
    (
        "message thread",
        f"select m.* from public.messages m where m.conversation_id = "
        f"(select id from public.conversations where business_id = {BIG} limit 1) order by m.created_at limit 200",
        False,
    ),
    (
        "customer lookup by phone (every inbound message)",
        f"select * from public.customers where business_id = {BIG} and phone = '+919800000123'",
        False,
    ),
    (
        "webhook idempotency check",
        "select id from public.webhook_events where provider = 'whatsapp_cloud' and event_type = 'message' "
        "and external_id = 'wamid.31337'",
        False,
    ),
    (
        "delivery worker: due messages",
        "select id from public.messages where direction = 'outbound' and status = 'queued' "
        "and next_attempt_at <= now() order by next_attempt_at, created_at limit 20",
        False,
    ),
]


def walk(plan: dict[str, Any], found: list[tuple[str, str, float]]) -> None:
    if plan.get("Node Type") == "Seq Scan":
        found.append(
            (
                plan["Relation Name"],
                plan["Node Type"],
                plan.get("Actual Rows", 0) * plan.get("Actual Loops", 1),
            )
        )
    for child in plan.get("Plans", []):
        walk(child, found)


async def main(admin_dsn: str) -> int:
    admin = await asyncpg.connect(admin_dsn)
    await admin.execute(f'drop database if exists "{DB}" with (force)')
    await admin.execute(f'create database "{DB}"')
    await admin.close()
    dsn = admin_dsn.rsplit("/", 1)[0] + f"/{DB}"
    conn = await asyncpg.connect(dsn)
    failures: list[str] = []
    try:
        await conn.execute(STUB.read_text(encoding="utf-8"))
        for path in MIGRATIONS:
            await conn.execute(path.read_text(encoding="utf-8"))
        print("Seeding (this takes ~10-30 s)...")
        await conn.execute(SEED)
        print(f"{'query':52} {'ms':>8}  plan")
        for name, sql, accepted in QUERIES:
            best = float("inf")
            scans: list[tuple[str, str, float]] = []
            for _ in range(3):
                raw = await conn.fetchval("explain (analyze, format json) " + sql)
                doc = json.loads(raw)[0]
                best = min(best, float(doc["Execution Time"]))
                scans = []
                walk(doc["Plan"], scans)
            big_scans = [s for s in scans if s[2] > 1000]
            note = (
                "ok"
                if not scans
                else "seq scan on " + ", ".join(f"{t}({int(r)} rows)" for t, _, r in scans)
            )
            verdict = ""
            if best > BUDGET_MS:
                failures.append(f"{name}: {best:.1f} ms > {BUDGET_MS:.0f} ms")
                verdict = "  <-- SLOW"
            if big_scans and not accepted:
                failures.append(f"{name}: sequential scan of {big_scans[0][0]}")
                verdict += "  <-- SEQ SCAN"
            print(f"{name:52} {best:8.2f}  {note}{verdict}")
    finally:
        await conn.close()
        admin = await asyncpg.connect(admin_dsn)
        await admin.execute(f'drop database if exists "{DB}" with (force)')
        await admin.close()
    if failures:
        print("\nFAILED:\n  - " + "\n  - ".join(failures))
        return 1
    print(f"\nAll queries within {BUDGET_MS:.0f} ms with no unexpected sequential scans.")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument(
        "--admin-dsn", default="postgresql://postgres:postgres@127.0.0.1:56322/postgres"
    )
    sys.exit(asyncio.run(main(parser.parse_args().admin_dsn)))
