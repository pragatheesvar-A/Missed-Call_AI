"""Verification of Supabase Auth access tokens (JWTs)."""

import logging
from dataclasses import dataclass
from uuid import UUID

import jwt
from jwt import PyJWKClient

from app.core.config import Settings
from app.core.errors import Unauthorized

logger = logging.getLogger(__name__)

_SYMMETRIC_ALGS = ["HS256"]
_ASYMMETRIC_ALGS = ["RS256", "ES256"]
_AUDIENCE = "authenticated"


@dataclass(frozen=True)
class AuthUser:
    id: UUID
    email: str | None


class TokenVerifier:
    """Validates signature, expiry, audience (and issuer when SUPABASE_URL is set).

    The algorithm is taken from an allow-list keyed on how the server is configured, never
    from the token itself, so ``alg: none`` and key-confusion downgrades are rejected.
    """

    def __init__(self, settings: Settings) -> None:
        self._secret = (
            settings.supabase_jwt_secret.get_secret_value()
            if settings.supabase_jwt_secret
            else None
        )
        self._issuer = f"{settings.supabase_url}/auth/v1" if settings.supabase_url else None
        self._jwks = (
            PyJWKClient(f"{self._issuer}/.well-known/jwks.json", cache_keys=True, timeout=5)
            if self._issuer
            else None
        )

    def verify(self, token: str) -> AuthUser:
        try:
            alg = jwt.get_unverified_header(token).get("alg")
            if alg in _SYMMETRIC_ALGS and self._secret:
                key: object = self._secret
                algorithms = _SYMMETRIC_ALGS
            elif alg in _ASYMMETRIC_ALGS and self._jwks:
                key = self._jwks.get_signing_key_from_jwt(token).key
                algorithms = _ASYMMETRIC_ALGS
            else:
                raise Unauthorized("Unsupported token")
            claims = jwt.decode(
                token,
                key,  # type: ignore[arg-type]
                algorithms=algorithms,
                audience=_AUDIENCE,
                issuer=self._issuer,
                options={"require": ["exp", "sub"]},
            )
            return AuthUser(id=UUID(claims["sub"]), email=claims.get("email"))
        except Unauthorized:
            raise
        except (jwt.PyJWTError, ValueError, KeyError) as exc:
            # Log the class only; the message can contain token fragments.
            logger.info("token_rejected", extra={"reason": type(exc).__name__})
            raise Unauthorized("Invalid or expired token") from exc
