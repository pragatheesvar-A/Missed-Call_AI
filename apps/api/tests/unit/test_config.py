import pytest
from pydantic import ValidationError

from app.core.config import Settings


def make(**kw: object) -> Settings:
    base: dict[str, object] = {
        "database_url": "postgresql://u:p@localhost:5432/db",
        "supabase_jwt_secret": "x" * 32,
    }
    return Settings(_env_file=None, **{**base, **kw})  # type: ignore[arg-type]


def test_database_url_is_rewritten_for_asyncpg() -> None:
    assert make().sqlalchemy_url.drivername == "postgresql+asyncpg"


@pytest.mark.parametrize("scheme", ["postgres", "postgresql"])
def test_plain_supabase_style_urls_accepted(scheme: str) -> None:
    s = make(database_url=f"{scheme}://u:p@h:6543/postgres")
    assert s.sqlalchemy_url.drivername == "postgresql+asyncpg"
    assert s.sqlalchemy_url.port == 6543


def test_sslmode_is_translated_not_passed_to_driver() -> None:
    s = make(database_url="postgresql://u:p@h/db?sslmode=require")
    assert "sslmode" not in s.sqlalchemy_url.query
    assert s.database_ssl == "require"
    assert make().database_ssl is None
    assert make(database_url="postgresql://u:p@h/db?sslmode=disable").database_ssl is None


def test_cors_origins_parsed_from_comma_separated_string() -> None:
    s = make(cors_origins="http://a.test, http://b.test/ ,")
    assert s.cors_origins == ["http://a.test", "http://b.test"]


def test_requires_some_way_to_verify_tokens() -> None:
    with pytest.raises(ValidationError, match="SUPABASE_JWT_SECRET"):
        make(supabase_jwt_secret=None, supabase_url=None)


def test_wildcard_cors_rejected_in_production() -> None:
    with pytest.raises(ValidationError, match="CORS_ORIGINS"):
        make(app_env="production", cors_origins="*")


def test_supabase_url_trailing_slash_removed() -> None:
    assert make(supabase_url="https://x.supabase.co/").supabase_url == "https://x.supabase.co"


def test_secret_is_not_leaked_by_repr() -> None:
    assert "x" * 32 not in repr(make())
