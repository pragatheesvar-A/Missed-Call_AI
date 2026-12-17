from fastapi import APIRouter

from app.api.v1 import (
    appointments,
    audit,
    billing,
    conversations,
    customer,
    dashboard,
    dev,
    insights,
    integrations,
    leads,
    listing,
    me,
    notifications,
    privacy,
    qualification,
    settings,
    telephony,
    voice,
    whatsapp,
)
from app.core.config import Settings


def build_v1_router(app_settings: Settings) -> APIRouter:
    router = APIRouter()
    router.include_router(me.router)
    router.include_router(customer.router)
    router.include_router(settings.router)
    router.include_router(leads.router)
    router.include_router(conversations.router)
    router.include_router(dashboard.router)
    router.include_router(insights.router)
    router.include_router(qualification.router)
    router.include_router(appointments.router)
    router.include_router(integrations.router)
    router.include_router(whatsapp.router)
    router.include_router(telephony.router)
    router.include_router(voice.router)
    router.include_router(billing.router)
    router.include_router(audit.router)
    router.include_router(notifications.router)
    router.include_router(privacy.router)
    router.include_router(listing.router)
    if not app_settings.is_production:
        router.include_router(dev.router)
    return router
