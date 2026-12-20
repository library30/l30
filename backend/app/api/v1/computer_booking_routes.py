# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Station, availability, and booking routes for public computers."""

from datetime import datetime, timedelta, timezone
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from ...core.database import get_db
from .dependencies import get_current_user
from ...models.computer import (
    Computer,
    ComputerReservation,
    ComputerStatus,
    ComputerReservationStatus,
)
from ...models.user import User

from ...services import floor_view_bus
from ...schemas.computer_booking import (
    StationResponse,
    StationListResponse,
    AvailabilitySlot,
    AvailabilityResponse,
    ComputerAvailability,
    RangeAvailabilityResponse,
    ReservationResponse as BookingReservationResponse,
)
from .computer_route_helpers import _STAFF_ROLES

router = APIRouter()


# =========================================================================
# Enhanced Booking Endpoints
# =========================================================================


@router.get("/stations", response_model=StationListResponse)
async def list_stations(
    computer_type: Optional[str] = Query(None),
    branch_id: Optional[int] = Query(None),
    status_filter: Optional[str] = Query(None, alias="status"),
    db: AsyncSession = Depends(get_db),
) -> StationListResponse:
    """List computer stations with real-time availability status."""
    from sqlalchemy import select

    query = select(Computer).where(Computer.is_active == True)

    if computer_type:
        query = query.where(Computer.computer_type == computer_type)

    if branch_id:
        query = query.where(Computer.branch_id == branch_id)

    if status_filter:
        query = query.where(Computer.status == status_filter)

    result = await db.execute(query.order_by(Computer.name))
    computers = list(result.scalars())

    return StationListResponse(
        items=[StationResponse.model_validate(c) for c in computers],
        total=len(computers),
    )


async def _resolve_hours_for_date(db: AsyncSession, target_date, tz):
    """Resolve open/close for a date as tz-aware datetimes.

    LibraryHoursOverride wins for the specific date, otherwise the weekly
    LibraryHours schedule. Returns (is_closed, open_dt_local, close_dt_local);
    open/close are None when the library is closed that day.
    """
    from ...models.homepage_content import LibraryHours, LibraryHoursOverride

    open_time = None
    close_time = None
    is_closed = False

    override_q = await db.execute(
        select(LibraryHoursOverride).where(LibraryHoursOverride.date == target_date)
    )
    override = override_q.scalar_one_or_none()
    if override is not None:
        is_closed = override.is_closed
        open_time = override.open_time
        close_time = override.close_time
    else:
        # LibraryHours uses JS day-of-week: 0=Sun, 1=Mon, ..., 6=Sat.
        js_dow = (target_date.weekday() + 1) % 7
        hours_q = await db.execute(select(LibraryHours).where(LibraryHours.day_of_week == js_dow))
        hours = hours_q.scalar_one_or_none()
        if hours is None or hours.is_closed:
            is_closed = True
        else:
            open_time = hours.open_time
            close_time = hours.close_time

    if is_closed or open_time is None or close_time is None:
        return True, None, None

    open_dt_local = datetime.combine(target_date, open_time, tzinfo=tz)
    close_dt_local = datetime.combine(target_date, close_time, tzinfo=tz)
    return False, open_dt_local, close_dt_local


def _build_hourly_slots(open_dt_local, close_dt_local, reservations) -> List[AvailabilitySlot]:
    """Hourly free/busy slots between open and close; last slot ends at close."""
    slots: List[AvailabilitySlot] = []
    slot_start_local = open_dt_local
    while slot_start_local + timedelta(hours=1) <= close_dt_local:
        slot_end_local = slot_start_local + timedelta(hours=1)
        slot_start_utc = slot_start_local.astimezone(timezone.utc)
        slot_end_utc = slot_end_local.astimezone(timezone.utc)
        is_available = not any(
            r.reserved_start_time < slot_end_utc and r.reserved_end_time > slot_start_utc
            for r in reservations
        )
        slots.append(
            AvailabilitySlot(
                start_time=slot_start_utc,
                end_time=slot_end_utc,
                is_available=is_available,
            )
        )
        slot_start_local = slot_end_local
    return slots


@router.get("/availability", response_model=AvailabilityResponse)
async def get_availability_slots(
    computer_id: int = Query(...),
    date: str = Query(..., description="Date in YYYY-MM-DD format"),
    db: AsyncSession = Depends(get_db),
) -> AvailabilityResponse:
    """Get availability time slots for a computer on a given date.

    Slots are built from the library's hours of operation (LibraryHoursOverride
    for the specific date, otherwise the weekly LibraryHours schedule) and
    rendered in the configured library timezone (settings.library_timezone).
    """
    from zoneinfo import ZoneInfo
    from datetime import date as date_cls
    from ...core.config import get_settings

    computer = await db.get(Computer, computer_id)
    if not computer:
        raise HTTPException(status_code=404, detail="Computer not found")

    try:
        target_date = date_cls.fromisoformat(date)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid date format, use YYYY-MM-DD") from None

    tz = ZoneInfo(get_settings().library_timezone)
    is_closed, open_dt_local, close_dt_local = await _resolve_hours_for_date(db, target_date, tz)
    if is_closed:
        return AvailabilityResponse(computer_id=computer_id, date=date, slots=[])

    day_start_local = datetime.combine(target_date, datetime.min.time(), tzinfo=tz)
    day_start_utc = day_start_local.astimezone(timezone.utc)
    day_end_utc = (day_start_local + timedelta(days=1)).astimezone(timezone.utc)

    result = await db.execute(
        select(ComputerReservation).where(
            ComputerReservation.computer_id == computer_id,
            ComputerReservation.status.in_(
                [
                    ComputerReservationStatus.confirmed,
                    ComputerReservationStatus.in_session,
                ]
            ),
            ComputerReservation.reserved_start_time < day_end_utc,
            ComputerReservation.reserved_end_time > day_start_utc,
        )
    )
    reservations = list(result.scalars())

    return AvailabilityResponse(
        computer_id=computer_id,
        date=date,
        slots=_build_hourly_slots(open_dt_local, close_dt_local, reservations),
    )


@router.get("/availability/range", response_model=RangeAvailabilityResponse)
async def get_availability_range(
    date: Optional[str] = Query(None, description="Start date YYYY-MM-DD, default today"),
    days: int = Query(1, ge=1, le=7, description="Number of days from the start date"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> RangeAvailabilityResponse:
    """Identity-free free/busy slots for every bookable computer over a date range.

    Powers the all-computers availability grid on the booking page. Carries no
    patron identity, only per-slot free/busy (same shape as /availability).
    Maintenance/offline computers are excluded since they cannot be booked.
    """
    from zoneinfo import ZoneInfo
    from datetime import date as date_cls
    from ...core.config import get_settings

    tz = ZoneInfo(get_settings().library_timezone)
    if date:
        try:
            start_date = date_cls.fromisoformat(date)
        except ValueError:
            raise HTTPException(
                status_code=400, detail="Invalid date format, use YYYY-MM-DD"
            ) from None
    else:
        start_date = datetime.now(tz).date()

    dates = [start_date + timedelta(days=i) for i in range(days)]
    window_start_utc = datetime.combine(dates[0], datetime.min.time(), tzinfo=tz).astimezone(
        timezone.utc
    )
    window_end_utc = (
        datetime.combine(dates[-1], datetime.min.time(), tzinfo=tz) + timedelta(days=1)
    ).astimezone(timezone.utc)

    comp_result = await db.execute(
        select(Computer)
        .where(Computer.is_active.is_(True))
        .where(Computer.status.notin_([ComputerStatus.maintenance, ComputerStatus.offline]))
        .order_by(Computer.computer_number.asc())
    )
    computers = list(comp_result.scalars())
    if not computers:
        return RangeAvailabilityResponse(start_date=start_date.isoformat(), days=days, computers=[])

    comp_ids = [c.id for c in computers]
    # One reservation query across the whole window; bucket per computer in
    # Python so this stays O(1) queries regardless of computer/day count.
    res_result = await db.execute(
        select(ComputerReservation).where(
            ComputerReservation.computer_id.in_(comp_ids),
            ComputerReservation.status.in_(
                [
                    ComputerReservationStatus.confirmed,
                    ComputerReservationStatus.in_session,
                ]
            ),
            ComputerReservation.reserved_start_time < window_end_utc,
            ComputerReservation.reserved_end_time > window_start_utc,
        )
    )
    by_computer: dict[int, list] = {cid: [] for cid in comp_ids}
    for r in res_result.scalars():
        by_computer[r.computer_id].append(r)

    # Resolve library hours once per date (shared across all computers).
    hours_by_date = {d: await _resolve_hours_for_date(db, d, tz) for d in dates}

    out: List[ComputerAvailability] = []
    for c in computers:
        slots: List[AvailabilitySlot] = []
        for d in dates:
            is_closed, open_dt_local, close_dt_local = hours_by_date[d]
            if is_closed:
                continue
            slots.extend(_build_hourly_slots(open_dt_local, close_dt_local, by_computer[c.id]))
        out.append(
            ComputerAvailability(
                computer_id=c.id,
                name=c.name,
                computer_number=c.computer_number,
                computer_type=c.computer_type.value
                if hasattr(c.computer_type, "value")
                else str(c.computer_type),
                max_session_minutes=c.max_session_minutes,
                slots=slots,
            )
        )

    return RangeAvailabilityResponse(start_date=start_date.isoformat(), days=days, computers=out)


@router.delete("/reservations/{reservation_id}", status_code=200)
async def delete_reservation(
    reservation_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict:
    """Cancel a reservation via DELETE."""
    reservation = await db.get(ComputerReservation, reservation_id)
    if not reservation:
        raise HTTPException(status_code=404, detail="Reservation not found")

    if reservation.patron_id != current_user.id and not current_user.role in _STAFF_ROLES:
        raise HTTPException(status_code=403, detail="Access denied")

    if reservation.status in (
        ComputerReservationStatus.completed,
        ComputerReservationStatus.cancelled,
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Reservation is already completed or cancelled",
        )

    reservation.status = ComputerReservationStatus.cancelled
    reservation.cancelled_by = current_user.id
    reservation.cancellation_reason = "Cancelled by patron"
    reservation.cancelled_at = datetime.now(timezone.utc)

    # Free up computer if it was reserved
    computer = await db.get(Computer, reservation.computer_id)
    if computer and computer.status == ComputerStatus.reserved:
        computer.status = ComputerStatus.available

    await db.commit()
    return {"message": "Reservation cancelled successfully", "reservation_id": reservation_id}


@router.post(
    "/reservations/{reservation_id}/check-in/walk-in", response_model=BookingReservationResponse
)
async def check_in_reservation(
    reservation_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> BookingReservationResponse:
    """Check in for an existing reservation."""
    reservation = await db.get(ComputerReservation, reservation_id)
    if not reservation:
        raise HTTPException(status_code=404, detail="Reservation not found")

    if reservation.patron_id != current_user.id and not current_user.role in _STAFF_ROLES:
        raise HTTPException(status_code=403, detail="Access denied")

    if reservation.status != ComputerReservationStatus.confirmed:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cannot check in: reservation status is {reservation.status}",
        )

    now = datetime.now(timezone.utc)
    reservation.status = ComputerReservationStatus.in_session
    reservation.checked_in_at = now
    reservation.actual_start_time = now

    computer = await db.get(Computer, reservation.computer_id)
    if computer:
        computer.status = ComputerStatus.in_use

    await db.commit()
    await db.refresh(reservation)
    await floor_view_bus.publish(
        "session_started",
        computer_id=reservation.computer_id,
        reservation_id=reservation.id,
    )
    return BookingReservationResponse.model_validate(reservation)
