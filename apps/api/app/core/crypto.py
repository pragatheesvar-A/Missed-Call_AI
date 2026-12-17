"""Symmetric encryption for secrets stored in the database (calendar refresh tokens) and for the
short-lived OAuth ``state`` parameter. Key: ENCRYPTION_KEY (a Fernet key), never committed."""

import json
from functools import lru_cache
from typing import Any

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import get_settings
from app.core.errors import AppError


class EncryptionNotConfigured(AppError):
    def __init__(self) -> None:
        super().__init__(
            503, "encryption_not_configured", "Server encryption key (ENCRYPTION_KEY) is not set"
        )


class CryptoError(Exception):
    """Ciphertext is invalid, tampered with, or expired."""


@lru_cache
def _fernet(key: str) -> Fernet:
    return Fernet(key.encode())


def _cipher() -> Fernet:
    secret = get_settings().encryption_key
    if secret is None:
        raise EncryptionNotConfigured()
    return _fernet(secret.get_secret_value())


def encrypt_text(value: str) -> str:
    return _cipher().encrypt(value.encode()).decode()


def decrypt_text(token: str) -> str:
    try:
        return _cipher().decrypt(token.encode()).decode()
    except InvalidToken as exc:
        raise CryptoError("cannot decrypt value") from exc


def seal(payload: dict[str, Any]) -> str:
    """Tamper-proof, time-stamped token (used as the OAuth state parameter)."""
    return _cipher().encrypt(json.dumps(payload).encode()).decode()


def unseal(token: str, *, ttl_seconds: int) -> dict[str, Any]:
    try:
        data = json.loads(_cipher().decrypt(token.encode(), ttl=ttl_seconds))
    except (InvalidToken, ValueError) as exc:
        raise CryptoError("invalid or expired token") from exc
    if not isinstance(data, dict):
        raise CryptoError("invalid token payload")
    return data
