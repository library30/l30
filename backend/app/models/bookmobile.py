# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import date, datetime, time
from enum import StrEnum
from typing import Optional

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Time,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.mixins import TimestampMixin


class BookmobileVisitStatus(StrEnum):
    SCHEDULED = "scheduled"
    CANCELLED = "cancelled"


class BookmobileStop(TimestampMixin, Base):
    __tablename__ = "bookmobile_stops"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    branch_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("branches.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    address_line1: Mapped[Optional[str]] = mapped_column(String(255))
    city: Mapped[Optional[str]] = mapped_column(String(100))
    state: Mapped[Optional[str]] = mapped_column(String(2))
    zip_code: Mapped[Optional[str]] = mapped_column(String(10))
    latitude: Mapped[Optional[float]] = mapped_column(Float)
    longitude: Mapped[Optional[float]] = mapped_column(Float)
    location_notes: Mapped[Optional[str]] = mapped_column(String(255))
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    display_order: Mapped[Optional[int]] = mapped_column(Integer, default=0)

    visits: Mapped[list["BookmobileVisit"]] = relationship(
        "BookmobileVisit",
        back_populates="stop",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class BookmobileVisit(TimestampMixin, Base):
    __tablename__ = "bookmobile_visits"
    __table_args__ = (
        UniqueConstraint("stop_id", "visit_date", "start_time", name="uq_bookmobile_visit_slot"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    stop_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("bookmobile_stops.id", ondelete="CASCADE"), nullable=False
    )
    visit_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    start_time: Mapped[time] = mapped_column(Time, nullable=False)
    end_time: Mapped[time] = mapped_column(Time, nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=BookmobileVisitStatus.SCHEDULED.value
    )
    cancellation_reason: Mapped[Optional[str]] = mapped_column(String(255))
    cancelled_by_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL")
    )
    cancelled_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    created_by_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL")
    )

    stop: Mapped["BookmobileStop"] = relationship("BookmobileStop", back_populates="visits")
