"""The audit trail: who did what, inside which business.

``record`` is called by the endpoints that change something security- or money-relevant, after
the change succeeded. It stores ids and short words only. It never raises: a problem writing the
trail is logged, and must not undo or block the action the person just took (already committed).

What may go into ``metadata`` is restricted here, in one place: small primitives only, short
strings, and any key that looks like a secret is dropped. Passwords, one-time codes, tokens and
message text are never passed in by any caller; this is a second line of defence, not the first.
"""

import logging
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import Tenant
from app.core.logging import request_id_var
from app.db.models import AuditEvent

logger = logging.getLogger(__name__)

_SECRETISH = ("password", "secret", "token", "otp", "code", "key", "authorization", "body", "text")
MAX_KEYS = 20
MAX_STRING = 200


def clean_metadata(metadata: dict[str, Any] | None) -> dict[str, Any]:
    """Keep only small, harmless values."""
    out: dict[str, Any] = {}
    for key, value in (metadata or {}).items():
        name = str(key)[:60]
        if any(part in name.lower() for part in _SECRETISH) or len(out) >= MAX_KEYS:
            continue
        if isinstance(value, bool | int | float) or value is None:
            out[name] = value
        elif isinstance(value, str):
            out[name] = value[:MAX_STRING]
        elif isinstance(value, list | tuple):
            out[name] = [str(v)[:60] for v in value[:20]]
    return out


async def record(
    session: AsyncSession,
    tenant: Tenant,
    action: str,
    *,
    target_type: str | None = None,
    target_id: UUID | str | None = None,
    metadata: dict[str, Any] | None = None,
) -> None:
    try:
        event = AuditEvent(
            business_id=tenant.business_id,
            actor_user_id=tenant.user.id,
            actor_role=tenant.role[:20],
            action=action[:80],
            target_type=target_type[:40] if target_type else None,
            target_id=str(target_id)[:100] if target_id is not None else None,
            metadata_=clean_metadata(metadata),
            request_id=request_id_var.get(),
        )
        # Its own short transaction: a problem here must not roll back or expire anything in the
        # request session (its objects are still needed to build the response).
        async with AsyncSession(bind=session.bind, expire_on_commit=False) as own:
            own.add(event)
            await own.commit()
    except Exception as exc:  # the action already happened; the trail must never undo it
        logger.error("audit_write_failed", extra={"action": action, "error": type(exc).__name__})
