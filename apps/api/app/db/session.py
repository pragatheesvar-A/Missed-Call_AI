"""Async SQLAlchemy engine/session management."""

from collections.abc import AsyncIterator
from functools import lru_cache

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import get_settings


def build_engine(**overrides: object) -> AsyncEngine:
    settings = get_settings()
    connect_args: dict[str, object] = {
        # Supabase's pooler runs pgbouncer in transaction mode, which cannot handle
        # asyncpg's server-side prepared-statement cache.
        "statement_cache_size": 0,
        "server_settings": {"application_name": "missedcall-api"},
        # Client-side cap on any one statement (cancels it). A server-side statement_timeout is
        # better still: set it on the database role (see docs/PRODUCTION.md); it cannot be a startup
        # parameter here because the pooler rejects unknown ones.
        "command_timeout": settings.db_command_timeout_seconds,
    }
    if settings.database_ssl:
        connect_args["ssl"] = settings.database_ssl
    kwargs: dict[str, object] = {
        "pool_pre_ping": True,
        "pool_recycle": 1_800,  # replace connections the pooler may have dropped
        "pool_timeout": settings.db_pool_timeout_seconds,
        "connect_args": connect_args,
    }
    kwargs.update(overrides)
    return create_async_engine(settings.sqlalchemy_url, **kwargs)


@lru_cache
def get_engine() -> AsyncEngine:
    settings = get_settings()
    return build_engine(pool_size=settings.db_pool_size, max_overflow=settings.db_max_overflow)


@lru_cache
def get_sessionmaker() -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(get_engine(), expire_on_commit=False)


async def get_session() -> AsyncIterator[AsyncSession]:
    """Request-scoped session. Writes commit explicitly; anything uncommitted is rolled back."""
    async with get_sessionmaker()() as session:
        yield session


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    """FastAPI dependency for background work that needs its own sessions (webhook follow-ups)."""
    return get_sessionmaker()
