"""The audit trail, for the business's owners and admins."""

from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query
from sqlalchemy import func, select

from app.api.deps import ADMIN_TENANT, SessionDep
from app.db.models import AuditEvent
from app.schemas.common import OutModel, Page

router = APIRouter(prefix="/audit", tags=["audit"])


class AuditOut(OutModel):
    id: UUID
    action: str
    actor_role: str | None
    actor_user_id: UUID | None
    target_type: str | None
    target_id: str | None
    metadata: dict[str, object]
    created_at: datetime


@router.get("", response_model=Page[AuditOut])
async def list_audit(
    tenant: ADMIN_TENANT,
    session: SessionDep,
    action: Annotated[str | None, Query(max_length=80, pattern=r"^[a-z_.]+$")] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Page[AuditOut]:
    conditions = [AuditEvent.business_id == tenant.business_id]
    if action:
        conditions.append(AuditEvent.action.startswith(action))
    total = await session.scalar(select(func.count(AuditEvent.id)).where(*conditions))
    rows = await session.scalars(
        select(AuditEvent)
        .where(*conditions)
        .order_by(AuditEvent.created_at.desc(), AuditEvent.id)
        .limit(limit)
        .offset(offset)
    )
    return Page[AuditOut](
        items=[
            AuditOut(
                id=r.id,
                action=r.action,
                actor_role=r.actor_role,
                actor_user_id=r.actor_user_id,
                target_type=r.target_type,
                target_id=r.target_id,
                metadata=r.metadata_,
                created_at=r.created_at,
            )
            for r in rows
        ],
        total=total or 0,
        limit=limit,
        offset=offset,
    )
