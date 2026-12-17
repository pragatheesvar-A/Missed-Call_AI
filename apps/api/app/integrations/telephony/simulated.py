"""Signing scheme for the *simulated* telephony provider.

Real providers (Phase 8) will bring their own scheme; this one mimics the common shape
(Stripe/Twilio-style): an HMAC-SHA256 over ``"<timestamp>.<raw body>"`` plus a timestamp header
that bounds the replay window.

    X-Webhook-Timestamp: 1789897200
    X-Webhook-Signature: v1=<hex hmac>
"""

import hashlib
import hmac
import time

TIMESTAMP_HEADER = "X-Webhook-Timestamp"
SIGNATURE_HEADER = "X-Webhook-Signature"
_SCHEME = "v1"


class SignatureError(Exception):
    """``reason`` is for our logs only; clients always get the same generic 401."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def sign(secret: str, timestamp: int, body: bytes) -> str:
    mac = hmac.new(secret.encode(), f"{timestamp}.".encode() + body, hashlib.sha256)
    return f"{_SCHEME}={mac.hexdigest()}"


def verify(
    secret: str,
    *,
    timestamp_header: str | None,
    signature_header: str | None,
    body: bytes,
    tolerance_seconds: int,
    now: float | None = None,
) -> None:
    if not timestamp_header or not signature_header:
        raise SignatureError("missing_headers")
    try:
        timestamp = int(timestamp_header)
    except ValueError:
        raise SignatureError("bad_timestamp") from None
    if abs((now if now is not None else time.time()) - timestamp) > tolerance_seconds:
        raise SignatureError("stale_timestamp")
    # Constant-time comparison so the signature can't be recovered by timing.
    if not hmac.compare_digest(sign(secret, timestamp, body), signature_header.strip()):
        raise SignatureError("bad_signature")
