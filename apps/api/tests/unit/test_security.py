import uuid
from datetime import timedelta
from types import SimpleNamespace

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec

from app.core.config import Settings
from app.core.errors import Unauthorized
from app.core.security import TokenVerifier
from tests.conftest import JWT_SECRET, make_token


def verifier(**kw: object) -> TokenVerifier:
    base: dict[str, object] = {
        "database_url": "postgresql://u:p@h/db",
        "supabase_jwt_secret": JWT_SECRET,
    }
    return TokenVerifier(Settings(_env_file=None, **{**base, **kw}))  # type: ignore[arg-type]


UID = uuid.uuid4()


def test_valid_token() -> None:
    user = verifier().verify(make_token(UID, email="a@b.co"))
    assert user.id == UID
    assert user.email == "a@b.co"


@pytest.mark.parametrize(
    "token",
    [
        pytest.param(make_token(UID, expires_in=timedelta(seconds=-5)), id="expired"),
        pytest.param(
            make_token(UID, secret="wrong-secret-wrong-secret-wrong-000"), id="bad-signature"
        ),
        pytest.param(make_token(UID, audience="anon"), id="wrong-audience"),
        pytest.param(make_token(UID, include_sub=False), id="missing-sub"),
        pytest.param("not-a-jwt", id="garbage"),
        pytest.param("", id="empty"),
    ],
)
def test_rejected_tokens(token: str) -> None:
    with pytest.raises(Unauthorized):
        verifier().verify(token)


def test_alg_none_is_rejected() -> None:
    forged = jwt.encode({"sub": str(UID), "aud": "authenticated"}, key=None, algorithm="none")
    with pytest.raises(Unauthorized):
        verifier().verify(forged)


def test_non_uuid_subject_is_rejected() -> None:
    token = jwt.encode(
        {"sub": "not-a-uuid", "aud": "authenticated", "exp": 4102444800}, JWT_SECRET, "HS256"
    )
    with pytest.raises(Unauthorized):
        verifier().verify(token)


def test_hs256_token_refused_when_only_jwks_is_configured() -> None:
    """A symmetric token must not be accepted just because SUPABASE_URL is set (key confusion)."""
    v = verifier(supabase_jwt_secret=None, supabase_url="https://x.supabase.co")
    with pytest.raises(Unauthorized):
        v.verify(make_token(UID))


def test_issuer_is_enforced_when_supabase_url_is_set() -> None:
    v = verifier(supabase_url="https://x.supabase.co")
    good = jwt.encode(
        {
            "sub": str(UID),
            "aud": "authenticated",
            "exp": 4102444800,
            "iss": "https://x.supabase.co/auth/v1",
        },
        JWT_SECRET,
        "HS256",
    )
    bad = jwt.encode(
        {
            "sub": str(UID),
            "aud": "authenticated",
            "exp": 4102444800,
            "iss": "https://evil.example/auth/v1",
        },
        JWT_SECRET,
        "HS256",
    )
    assert v.verify(good).id == UID
    with pytest.raises(Unauthorized):
        v.verify(bad)


def test_asymmetric_token_verified_through_jwks() -> None:
    """Mirrors what newer Supabase projects (and the local CLI) issue: ES256 via JWKS."""
    key = ec.generate_private_key(ec.SECP256R1())
    issuer = "https://x.supabase.co/auth/v1"
    v = verifier(supabase_jwt_secret=None, supabase_url="https://x.supabase.co")
    v._jwks = SimpleNamespace(  # type: ignore[assignment]
        get_signing_key_from_jwt=lambda _t: SimpleNamespace(key=key.public_key())
    )
    claims = {"sub": str(UID), "aud": "authenticated", "exp": 4102444800, "iss": issuer}
    assert v.verify(jwt.encode(claims, key, "ES256", headers={"kid": "k1"})).id == UID

    other = ec.generate_private_key(ec.SECP256R1())
    with pytest.raises(Unauthorized):
        v.verify(jwt.encode(claims, other, "ES256", headers={"kid": "k1"}))
