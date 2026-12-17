"""Data-subject requests: erase a customer's personal data (e.g. a deletion request under India's
DPDP Act, or a customer who asks to be forgotten). Owner/admin only, tenant-scoped, audited in logs
by id (never by number or name)."""

import logging
from uuid import UUID

from fastapi import APIRouter
from sqlalchemy import Select, delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import ADMIN_TENANT, SessionDep
from app.core.errors import NotFound
from app.db.models import (
    Appointment,
    Call,
    Conversation,
    Customer,
    Lead,
    Message,
    Notification,
)
from app.schemas.common import OutModel
from app.services import audit

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/privacy", tags=["privacy"])


class ErasureOut(OutModel):
    leads: int
    conversations: int
    messages: int
    appointments: int
    calls: int
    notifications: int


@router.delete("/customers/{customer_id}", response_model=ErasureOut)
async def erase_customer(
    customer_id: UUID, tenant: ADMIN_TENANT, session: SessionDep
) -> ErasureOut:
    """Permanently delete a customer and everything hung off them: leads, conversations, messages,
    appointments and call-log rows for their number. Irreversible. Not touched: events already
    created in the business's own Google Calendar (delete them there), and billing records (they
    belong to the business, not the customer)."""
    customer = await session.scalar(
        select(Customer).where(
            Customer.id == customer_id, Customer.business_id == tenant.business_id
        )
    )
    if customer is None:
        raise NotFound("Customer not found")
    counts = await _erase(session, tenant.business_id, customer)
    await session.commit()
    logger.info(
        "customer_erased",
        extra={
            "business_id": str(tenant.business_id),
            "customer_id": str(customer_id),
            **counts.model_dump(),
        },
    )
    await audit.record(
        session,
        tenant,
        "privacy.customer_erased",
        target_type="customer",
        target_id=customer_id,
        metadata=counts.model_dump(),
    )
    return counts


async def _erase(session: AsyncSession, business_id: UUID, customer: Customer) -> ErasureOut:
    async def count(stmt: Select[tuple[int]]) -> int:
        return int(await session.scalar(stmt) or 0)

    conversation_ids = select(Conversation.id).where(Conversation.customer_id == customer.id)
    same_caller = (Call.business_id == business_id) & (Call.from_phone == customer.phone)
    counts = ErasureOut(
        leads=await count(select(func.count(Lead.id)).where(Lead.customer_id == customer.id)),
        conversations=await count(
            select(func.count(Conversation.id)).where(Conversation.customer_id == customer.id)
        ),
        messages=await count(
            select(func.count(Message.id)).where(Message.conversation_id.in_(conversation_ids))
        ),
        appointments=await count(
            select(func.count(Appointment.id)).where(Appointment.customer_id == customer.id)
        ),
        calls=await count(select(func.count(Call.id)).where(same_caller)),
        notifications=0,
    )
    # Notifications name the customer ("Rahul Kumar is waiting for a person"), so they go too.
    lead_ids = [
        str(i)
        for i in (await session.scalars(select(Lead.id).where(Lead.customer_id == customer.id)))
    ]
    if lead_ids:
        gone = await session.execute(
            delete(Notification).where(
                Notification.business_id == business_id,
                Notification.data["lead_id"].astext.in_(lead_ids),
            )
        )
        counts.notifications = int(gone.rowcount or 0)  # type: ignore[attr-defined]
    # The call log stores the caller number itself, so the FK cascade does not cover it.
    await session.execute(delete(Call).where(same_caller))
    await session.delete(customer)  # cascades: leads, conversations, messages, appointments
    return counts
