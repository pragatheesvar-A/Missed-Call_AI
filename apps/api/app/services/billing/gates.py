"""Billing checks used by the customer-facing automation (missed calls, AI, follow-ups).

The rule for all of them: never lose a customer. A missed call always becomes a lead, even when the
subscription has lapsed or the month's lead allowance is used up; what is withheld is what costs
money or is a premium feature (automatic WhatsApp follow-up, AI replies), and the owner is told why.
"""

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.billing.plans import Metric
from app.services.billing.entitlements import check_quota


async def lead_followup_allowed(session: AsyncSession, business_id: UUID) -> tuple[bool, str]:
    """May an automatic follow-up be sent for a lead that was just created (and already counted)?"""
    quota = await check_quota(session, business_id, Metric.LEADS)
    if quota.reason == "subscription_inactive":
        return False, "skipped_subscription_inactive"
    if quota.used > quota.limit:  # this lead is over the month's allowance
        return False, "skipped_plan_limit"
    return True, "queued"
