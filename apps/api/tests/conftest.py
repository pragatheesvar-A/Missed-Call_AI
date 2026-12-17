"""Test harness.

Integration tests run against a real PostgreSQL database named ``*_test`` which is dropped and
rebuilt from ``supabase/migrations`` at the start of every run. Point ``TEST_DATABASE_URL`` at any
Postgres server you are happy to create databases on (default: the local Supabase stack).
"""

import asyncio
import os
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import asyncpg
import httpx
import jwt
import pytest
import pytest_asyncio
from cryptography.fernet import Fernet
from fastapi import FastAPI
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool

JWT_SECRET = "test-secret-test-secret-test-secret-32b"
WEBHOOK_SECRET = "test-webhook-secret-not-a-real-credential"
TEST_DB_URL = os.environ.get(
    "TEST_DATABASE_URL", "postgresql://postgres:postgres@127.0.0.1:56322/missedcall_test"
)

# Kept for the opt-in live tests only; the normal suite never talks to Anthropic.
LIVE_ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY")

# Must be set before `app` modules read settings.
os.environ.update(
    APP_ENV="test",
    DATABASE_URL=TEST_DB_URL,
    SUPABASE_JWT_SECRET=JWT_SECRET,
    WEBHOOK_SIGNING_SECRET=WEBHOOK_SECRET,
    ANTHROPIC_API_KEY="",
    ENCRYPTION_KEY=Fernet.generate_key().decode(),
    GOOGLE_CLIENT_ID="test-client-id",
    GOOGLE_CLIENT_SECRET="test-client-secret",
    GOOGLE_REDIRECT_URI="http://localhost:8010/api/v1/integrations/google/callback",
    FRONTEND_URL="http://localhost:3000",
    CALENDAR_PROVIDER="google",
    EXOTEL_WEBHOOK_TOKEN="exotel-test-token-not-a-real-credential",
    VOICE_MOCK_SECRET="voice-test-secret-not-a-real-credential",
    SUPABASE_URL="",
    LOG_LEVEL="WARNING",
    CORS_ORIGINS="http://localhost:3000",
)

from app.core.config import Settings  # noqa: E402

# Settings not pinned above fall back to their code defaults, never to the developer's apps/api/.env:
# local demo choices there (a fake WhatsApp server, billing checks off, real keys) must not change what
# the suite tests, or a green run would depend on whose machine it ran on.
Settings.model_config["env_file"] = None

from app.api.deps import get_verifier  # noqa: E402
from app.core.config import get_settings  # noqa: E402
from app.core.security import TokenVerifier  # noqa: E402
from app.db.session import get_session, get_session_factory  # noqa: E402
from app.integrations.calendar.factory import get_calendar_factory  # noqa: E402
from app.integrations.calendar.mock import MockCalendarProvider  # noqa: E402
from app.integrations.llm.factory import (
    get_llm_client,
    get_llm_client_fast,
    get_llm_resolver,
    get_llm_resolver_fast,
)  # noqa: E402
from app.main import create_app  # noqa: E402
from tests.fakes import FakeLLM  # noqa: E402

ROOT = Path(__file__).resolve().parents[3]
MIGRATIONS = sorted((ROOT / "supabase" / "migrations").glob("*.sql"))
STUB = Path(__file__).parent / "sql" / "00_supabase_stub.sql"

TABLES = (
    "auth.users, public.businesses, public.customers, public.customer_profiles, "
    "public.leads, public.conversations, public.messages"  # cascades cover the rest
)


def _asyncpg_dsn(url: str, database: str | None = None) -> str:
    u = make_url(url)
    if database:
        u = u.set(database=database)
    return u.render_as_string(hide_password=False).replace("postgresql+asyncpg", "postgresql")


async def _rebuild_database() -> None:
    db_name = make_url(TEST_DB_URL).database or ""
    if not db_name.endswith("_test"):
        raise RuntimeError(f"Refusing to rebuild database {db_name!r}: name must end with '_test'")
    try:
        admin = await asyncpg.connect(_asyncpg_dsn(TEST_DB_URL, "postgres"), timeout=5)
    except (OSError, asyncpg.PostgresError) as exc:
        raise RuntimeError(
            "Cannot reach PostgreSQL for integration tests. Start the local stack with "
            "`npx supabase start` (from the repo root) or set TEST_DATABASE_URL."
        ) from exc
    try:
        await admin.execute(f'drop database if exists "{db_name}" with (force)')
        await admin.execute(f'create database "{db_name}"')
    finally:
        await admin.close()

    conn = await asyncpg.connect(_asyncpg_dsn(TEST_DB_URL))
    try:
        await conn.execute(STUB.read_text(encoding="utf-8"))
        for path in MIGRATIONS:
            await conn.execute(path.read_text(encoding="utf-8"))
    finally:
        await conn.close()


@pytest.fixture(scope="session")
def _database() -> None:
    asyncio.run(_rebuild_database())


@pytest_asyncio.fixture
async def engine(_database: None) -> AsyncIterator[AsyncEngine]:
    url = make_url(TEST_DB_URL).set(drivername="postgresql+asyncpg")
    eng = create_async_engine(url, poolclass=NullPool)
    async with eng.begin() as conn:
        await conn.execute(text(f"truncate {TABLES} cascade"))
    yield eng
    await eng.dispose()


@pytest_asyncio.fixture
async def db(engine: AsyncEngine) -> AsyncIterator[AsyncSession]:
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        yield session


@pytest_asyncio.fixture
async def app(engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch) -> FastAPI:
    get_settings.cache_clear()
    application = create_app()
    maker = async_sessionmaker(engine, expire_on_commit=False)

    async def _session() -> AsyncIterator[AsyncSession]:
        async with maker() as session:
            yield session

    application.dependency_overrides[get_session] = _session
    application.dependency_overrides[get_session_factory] = lambda: maker
    application.dependency_overrides[get_verifier] = lambda: TokenVerifier(get_settings())
    monkeypatch.setattr("app.main.get_engine", lambda: engine)
    return application


@pytest_asyncio.fixture
async def client(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


@pytest.fixture
def fake_llm(app: FastAPI) -> FakeLLM:
    """Replaces Claude for the app under test with a scripted fake (queue turns with .queue())."""
    llm = FakeLLM()
    app.dependency_overrides[get_llm_client] = lambda: llm
    app.dependency_overrides[get_llm_client_fast] = lambda: llm
    app.dependency_overrides[get_llm_resolver] = lambda: lambda: llm
    app.dependency_overrides[get_llm_resolver_fast] = lambda: lambda: llm
    return llm


@pytest.fixture
def calendar(app: FastAPI) -> MockCalendarProvider:
    """An in-memory calendar standing in for Google for the app under test."""
    mock = MockCalendarProvider()
    app.dependency_overrides[get_calendar_factory] = lambda: lambda _connection: mock
    return mock


def make_token(
    user_id: uuid.UUID,
    *,
    email: str | None = None,
    secret: str = JWT_SECRET,
    audience: str = "authenticated",
    expires_in: timedelta = timedelta(hours=1),
    algorithm: str = "HS256",
    include_sub: bool = True,
) -> str:
    claims: dict[str, object] = {
        "aud": audience,
        "exp": datetime.now(UTC) + expires_in,
        "email": email or f"{user_id}@example.com",
    }
    if include_sub:
        claims["sub"] = str(user_id)
    return jwt.encode(claims, secret, algorithm=algorithm)


class TestUser:
    __test__ = False  # not a test class

    def __init__(self, user_id: uuid.UUID, email: str) -> None:
        self.id = user_id
        self.email = email

    @property
    def headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {make_token(self.id, email=self.email)}"}


@pytest.fixture
def make_user(engine: AsyncEngine) -> Callable[[str], Awaitable[TestUser]]:
    async def _make(name: str = "user") -> TestUser:
        uid = uuid.uuid4()
        email = f"{name}-{uid.hex[:6]}@example.com"
        async with engine.begin() as conn:
            await conn.execute(
                text("insert into auth.users (id, email) values (:id, :email)"),
                {"id": uid, "email": email},
            )
        return TestUser(uid, email)

    return _make


@pytest.fixture
def onboard(client: httpx.AsyncClient) -> Callable[..., Awaitable[dict[str, Any]]]:
    async def _onboard(user: TestUser, name: str = "Test Biz") -> dict[str, Any]:
        resp = await client.post(
            "/api/v1/businesses",
            json={"name": name, "industry": "ac_service"},
            headers=user.headers,
        )
        assert resp.status_code == 201, resp.text
        return dict(resp.json())

    return _onboard


def pytest_sessionfinish(session: pytest.Session) -> None:
    """`WRITE_SAMPLE_DOCS=1 pytest` regenerates docs/SAMPLE_CONVERSATIONS.md from the scenario suite."""
    if not os.environ.get("WRITE_SAMPLE_DOCS"):
        return
    from tests.sample_docs import write_sample_conversations

    write_sample_conversations(ROOT / "docs" / "SAMPLE_CONVERSATIONS.md")
