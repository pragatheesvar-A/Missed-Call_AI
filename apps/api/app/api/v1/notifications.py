"""The team's in-app notifications: new leads, customers waiting, booking requests."""

from datetime import datetime
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Query
from sqlalchemy import func, select

from app.api.deps import SessionDep, TenantDep
from app.core.errors import NotFound
from app.db.models import Notification
from app.schemas.common import OutModel
from app.services import notifications as svc

router = APIRouter(prefix="/notifications", tags=["notifications"])


class NotificationOut(OutModel):
    id: UUID
    type: str
    title: str
    body: str | None
    data: dict[str, Any]
    read_at: datetime | None
    created_at: datetime


class NotificationList(OutModel):
    items: list[NotificationOut]
    unread: int  # across the whole business, not just this page


@router.get("", response_model=NotificationList)
async def list_notifications(
    tenant: TenantDep,
    session: SessionDep,
    unread_only: bool = False,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> NotificationList:
    where = [Notification.business_id == tenant.business_id]
    rows = await session.scalars(
        select(Notification)
        .where(*where, *([Notification.read_at.is_(None)] if unread_only else []))
        .order_by(Notification.created_at.desc(), Notification.id)
        .limit(limit)
    )
    unread = await session.scalar(
        select(func.count(Notification.id)).where(*where, Notification.read_at.is_(None))
    )
    return NotificationList(
        items=[NotificationOut.model_validate(n) for n in rows], unread=int(unread or 0)
    )


@router.post("/read-all")
async def read_all(tenant: TenantDep, session: SessionDep) -> dict[str, int]:
    return {"marked": await svc.mark_all_read(session, tenant.business_id)}


@router.post("/{notification_id}/read", response_model=None)
async def read_one(
    notification_id: UUID, tenant: TenantDep, session: SessionDep
) -> dict[str, bool]:
    if not await svc.mark_read(session, tenant.business_id, notification_id):
        raise NotFound(
            "Notification not found"
        )  # another business's id looks the same as a missing one
    return {"ok": True}
