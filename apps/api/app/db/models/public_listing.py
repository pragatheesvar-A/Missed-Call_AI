from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, text
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.models.base import Base, Timestamps, UUIDPrimaryKey

if TYPE_CHECKING:
    from app.db.models.tenancy import Business


class PublicListing(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "public_listings"

    business_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("businesses.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
    )

    listing_status: Mapped[str] = mapped_column(server_default=text("'pending'"))
    listing_enabled: Mapped[bool] = mapped_column(server_default=text("false"))

    display_name: Mapped[str | None]
    description: Mapped[str | None]

    address: Mapped[str | None]
    area: Mapped[str | None]
    city: Mapped[str | None]
    pincode: Mapped[str | None]
    latitude: Mapped[float | None]
    longitude: Mapped[float | None]

    public_phone: Mapped[str | None]
    public_whatsapp: Mapped[str | None]

    slug: Mapped[str | None]

    business: Mapped[Business] = relationship(foreign_keys=[business_id])
