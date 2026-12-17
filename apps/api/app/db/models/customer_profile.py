import uuid

from sqlalchemy import ForeignKey
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.models.base import Base, Timestamps, UUIDPrimaryKey


class CustomerProfile(UUIDPrimaryKey, Timestamps, Base):
    """Public-portal user profile for the /services/* discovery experience.

    One row per customer (user_id is unique).  Separate from the CRM `customers`
    table, which stores business→phone contacts used by the lead/conversation pipeline.
    """

    __tablename__ = "customer_profiles"

    user_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("auth.users.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
    )
    display_name: Mapped[str | None]
    location_city: Mapped[str | None]
    location_area: Mapped[str | None]
