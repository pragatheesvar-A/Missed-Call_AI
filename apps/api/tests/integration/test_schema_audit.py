"""Audits the database schema as built by the migrations: the properties a production database
needs regardless of which feature added a table. A new table that forgets RLS, a primary key or an
index on its foreign keys fails here."""

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

TABLES = """
    select c.relname from pg_class c join pg_namespace n on n.oid = c.relnamespace
    where n.nspname = 'public' and c.relkind = 'r'
"""


async def names(engine: AsyncEngine, sql: str) -> list[str]:
    async with engine.connect() as conn:
        return sorted(str(r[0]) for r in await conn.execute(text(sql)))


async def test_every_table_has_row_level_security_enabled(engine: AsyncEngine) -> None:
    assert await names(engine, TABLES + " and not c.relrowsecurity") == []


async def test_every_table_has_a_primary_key(engine: AsyncEngine) -> None:
    sql = (
        TABLES  # noqa: S608 - fixed literals, no user input
        + " and not exists (select 1 from pg_index i where i.indrelid = c.oid and i.indisprimary)"
    )
    assert await names(engine, sql) == []


async def test_the_anonymous_role_can_do_nothing_with_any_table(engine: AsyncEngine) -> None:
    sql = (
        TABLES
        + " and (has_table_privilege('anon', c.oid, 'select') or has_table_privilege('anon', c.oid, 'insert')"
        " or has_table_privilege('anon', c.oid, 'update') or has_table_privilege('anon', c.oid, 'delete'))"
    )
    assert await names(engine, sql) == []


async def test_signed_in_users_cannot_write_tables_directly(engine: AsyncEngine) -> None:
    """All writes go through the API, which enforces roles, plans and validation. Supabase exposes
    the database over PostgREST with the browser token, so a table the authenticated role could
    write would bypass all of that, subject only to RLS."""
    sql = (
        TABLES + " and (has_table_privilege('authenticated', c.oid, 'insert')"
        " or has_table_privilege('authenticated', c.oid, 'update')"
        " or has_table_privilege('authenticated', c.oid, 'delete'))"
    )
    assert await names(engine, sql) == []


async def test_every_tenant_table_has_a_business_id_that_cannot_be_null(
    engine: AsyncEngine,
) -> None:
    no_tenant = await names(
        engine,
        """select table_name from information_schema.tables t
           where table_schema = 'public' and table_type = 'BASE TABLE' and not exists (
             select 1 from information_schema.columns c where c.table_schema = 'public'
             and c.table_name = t.table_name and c.column_name = 'business_id')""",
    )
    # businesses IS the tenant; profiles are per-user (a user may belong to several businesses).
    assert no_tenant == ["businesses", "profiles"]
    nullable = await names(
        engine,
        """select table_name from information_schema.columns where table_schema = 'public'
           and column_name = 'business_id' and is_nullable = 'YES'""",
    )
    # The idempotency/outbox ledgers record events that may not resolve to a tenant (for example an
    # unknown phone number). They are server-only: RLS is on and no client policy exists.
    assert nullable == ["outbox_events", "webhook_events"]
    async with engine.connect() as conn:
        for table in nullable:
            n = (
                await conn.execute(
                    text(
                        "select count(*) from pg_policies where schemaname = 'public' and tablename = :t"
                    ),
                    {"t": table},
                )
            ).scalar_one()
            assert n == 0, f"{table} must not be readable by clients"


async def test_every_business_id_is_a_cascading_foreign_key_to_businesses(
    engine: AsyncEngine,
) -> None:
    sql = """
        select c.relname from pg_class c join pg_namespace n on n.oid = c.relnamespace
        join pg_attribute a on a.attrelid = c.oid and a.attname = 'business_id' and not a.attisdropped
        where n.nspname = 'public' and c.relkind = 'r' and not exists (
          select 1 from pg_constraint k where k.conrelid = c.oid and k.contype = 'f'
          and k.confrelid = 'public.businesses'::regclass and k.conkey = array[a.attnum]
          and k.confdeltype = 'c') and c.relname <> 'webhook_events'"""
    assert await names(engine, sql) == []
    # The one deliberate exception: the webhook ledger keeps its rows (business_id becomes null) when a
    # business is deleted, so a provider retry for an old event can still be recognised as a duplicate.
    async with engine.connect() as conn:
        rule = (
            await conn.execute(
                text(
                    """select confdeltype::text from pg_constraint where contype = 'f'
                       and conrelid = 'public.webhook_events'::regclass
                       and confrelid = 'public.businesses'::regclass"""
                )
            )
        ).scalar_one()
    assert rule == "n"  # SET NULL


async def test_every_foreign_key_column_has_an_index(engine: AsyncEngine) -> None:
    """Without one, deleting a parent row scans the child table and joins cannot use an index."""
    sql = """
        select k.conrelid::regclass::text || '.' || a.attname
        from pg_constraint k
        join pg_attribute a on a.attrelid = k.conrelid and a.attnum = k.conkey[1]
        where k.contype = 'f' and k.connamespace = 'public'::regnamespace and not exists (
          select 1 from pg_index i where i.indrelid = k.conrelid and i.indkey[0] = k.conkey[1])"""
    assert await names(engine, sql) == []


async def test_security_definer_functions_pin_their_search_path(engine: AsyncEngine) -> None:
    """A SECURITY DEFINER function without a fixed search_path can be hijacked by a same-named object."""
    sql = """select proname from pg_proc where pronamespace = 'public'::regnamespace and prosecdef
             and not coalesce(proconfig::text like '%search_path=%', false)"""
    assert await names(engine, sql) == []


async def test_every_client_policy_checks_who_is_asking(engine: AsyncEngine) -> None:
    """Each policy must mention a membership or ownership check; a bare true would expose every tenant."""
    async with engine.connect() as conn:
        rows = (
            await conn.execute(
                text(
                    "select tablename, policyname, qual from pg_policies where schemaname = 'public'"
                )
            )
        ).all()
    assert rows, "expected RLS policies"
    for table, policy, qual in rows:
        q = (qual or "").replace(" ", "").lower()
        assert q not in {"", "true", "(true)"}, f"{table}.{policy} is not restrictive"
        assert any(t in q for t in ("is_business_member", "has_business_role", "uid()")), (
            f"{table}.{policy} does not check the caller: {qual}"
        )


@pytest.mark.parametrize(
    ("table", "column"),
    [("leads", "status"), ("subscriptions", "status")],
)
async def test_state_columns_are_constrained(engine: AsyncEngine, table: str, column: str) -> None:
    """Status columns carry a CHECK constraint so a bug cannot store an unknown state."""
    async with engine.connect() as conn:
        n = (
            await conn.execute(
                text(
                    """select count(*) from pg_constraint k join pg_attribute a
                       on a.attrelid = k.conrelid and a.attnum = any(k.conkey)
                       where k.contype = 'c' and k.conrelid = cast(:t as regclass) and a.attname = :c"""
                ),
                {"t": f"public.{table}", "c": column},
            )
        ).scalar_one()
    assert n >= 1, f"{table}.{column} has no CHECK constraint"
