# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Rooms reservation booking routes."""

from app.core.logging import get_logger
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ...core.database import get_db
from ...core.rate_limit import limiter
from ...models.room import (
    ReservationStatus,
    Room,
    RoomReservation,
)
from ...models.user import User
from ...schemas.room import (
    ReservationBriefResponse,
    ReservationCreate,
    ReservationResponse,
    RoomAvailabilityResponse,
    RoomAvailabilitySlot,
)
from ...services import room_service
from .auth import get_current_user

logger = get_logger(__name__)

router = APIRouter()


# ============================================================================
# Reservation Booking (Authenticated)
# ============================================================================


@router.post(
    "/{room_id}/reservations",
    response_model=ReservationResponse,
    status_code=status.HTTP_201_CREATED,
)
@limiter.limit("10/minute")
async def create_reservation(
    request: Request,
    room_id: int,
    reservation_in: ReservationCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Create a new room reservation.

    Study rooms and computer labs are auto-approved.
    Meeting rooms and event spaces require staff approval.
    Recurring reservations always require staff approval.
    """
    # Override room_id from path
    if reservation_in.room_id != room_id:
        reservation_in.room_id = room_id

    # Get room with lock to prevent race conditions
    result = await db.execute(
        select(Room).where(Room.id == room_id).where(Room.is_active == True).with_for_update()
    )
    room = result.scalar_one_or_none()
    if not room:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Room not found")

    # Validate reservation rules
    validation_errors = await room_service.validate_reservation_rules(
        db, room, reservation_in.start_time, reservation_in.end_time, current_user
    )
    if validation_errors:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="; ".join(validation_errors)
        )

    # Check attendee count
    if reservation_in.attendee_count > room.capacity:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Attendee count ({reservation_in.attendee_count}) exceeds room capacity ({room.capacity})",
        )

    # Require meeting-room policy acknowledgement when room is approval-gated
    if room.requires_approval and not getattr(reservation_in, "policy_acknowledged", False):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Meeting room policy must be acknowledged",
        )

    # Per-patron rolling 30-day cap (opt-in; NULL = unlimited)
    cap = getattr(room, "max_bookings_per_patron_per_month", None)
    if cap is not None and current_user is not None:
        existing_count = await room_service.count_patron_room_bookings_last_30_days(
            db, current_user.id, room_id
        )
        if existing_count >= cap:
            reset_date = (datetime.now(timezone.utc) + timedelta(days=30)).strftime("%m/%d/%Y")
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    f"Patron has reached the booking limit for this room "
                    f"({cap} per 30 days). Limit resets {reset_date}."
                ),
            )

    # Check availability
    is_available = await room_service.check_room_availability(
        db, room_id, reservation_in.start_time, reservation_in.end_time
    )
    if not is_available:
        conflicts = await room_service.get_conflicting_reservations(
            db, room_id, reservation_in.start_time, reservation_in.end_time
        )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Room is not available for the requested time. {len(conflicts)} conflicting reservation(s) found.",
        )

    # Create reservation
    reservation = await room_service.create_reservation(
        db=db,
        room=room,
        patron=current_user,
        start_time=reservation_in.start_time,
        end_time=reservation_in.end_time,
        purpose=reservation_in.purpose,
        attendee_count=reservation_in.attendee_count,
        equipment_requested=reservation_in.equipment_requested,
        contact_name=reservation_in.contact_name,
        contact_email=reservation_in.contact_email or current_user.email,
        contact_phone=reservation_in.contact_phone,
        is_recurring=reservation_in.is_recurring,
        recurrence_pattern=reservation_in.recurrence_pattern,
        recurrence_end_date=reservation_in.recurrence_end_date,
        accommodation_requested=getattr(reservation_in, "accommodation_requested", False) or False,
        accommodation_details=getattr(reservation_in, "accommodation_details", None),
        policy_acknowledged=getattr(reservation_in, "policy_acknowledged", False) or False,
    )

    # Create child reservations for recurring bookings
    if reservation_in.is_recurring:
        await room_service.create_recurring_reservations(db, reservation, room)

    await db.commit()
    await db.refresh(reservation)

    # Send confirmation email
    try:
        await room_service.send_reservation_confirmation(reservation, room, current_user)
        reservation.confirmation_sent_at = datetime.now(timezone.utc)
        await db.commit()
    except Exception as e:  # noqa: BLE001  # best-effort confirmation email — reservation already created
        logger.error(f"Failed to send confirmation email: {e}")

    logger.info(
        "Room reservation created",
        extra={
            "reservation_id": reservation.id,
            "room_id": room_id,
            "patron_id": current_user.id,
            "status": str(reservation.status),
        },
    )

    return ReservationResponse(
        **{k: v for k, v in reservation.__dict__.items() if not k.startswith("_")},
        room_name=room.name,
        patron_name=f"{current_user.first_name} {current_user.last_name}",
    )


@router.get("/{room_id}/availability/range", response_model=list[RoomAvailabilityResponse])
@limiter.limit("30/minute")
async def get_room_availability_range(
    request: Request,
    room_id: int,
    start_date: str = Query(..., description="Start date in YYYY-MM-DD format"),
    end_date: str = Query(..., description="End date in YYYY-MM-DD format"),
    db: AsyncSession = Depends(get_db),
):
    """
    Get availability calendar for a room across a date range.

    Returns available time slots for each day in the range, excluding already-booked slots.
    """
    try:
        start = datetime.strptime(start_date, "%Y-%m-%d").replace(tzinfo=timezone.utc)
        end = datetime.strptime(end_date, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid date format. Use YYYY-MM-DD"
        ) from None

    if end <= start:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="end_date must be after start_date"
        )

    # Validate date range is not too large (max 90 days)
    date_diff = (end - start).days
    if date_diff > 90:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Date range cannot exceed 90 days"
        )

    today = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)

    # Get room
    result = await db.execute(select(Room).where(Room.id == room_id).where(Room.is_active == True))
    room = result.scalar_one_or_none()
    if not room:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Room not found")

    # Validate dates are within advance booking limit
    if start < today:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot check availability for past dates",
        )

    max_date = today + timedelta(days=room.advance_booking_days)
    if start > max_date:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cannot check availability more than {room.advance_booking_days} days in advance",
        )

    availability_list = []
    current_date = start

    while current_date < end:
        # Skip dates beyond advance booking limit
        max_date = today + timedelta(days=room.advance_booking_days)
        if current_date > max_date:
            break

        # Get available slots
        slots = await room_service.get_room_availability_slots(db, room, current_date)

        # Get reservations for this date (for display)
        day_start = current_date
        day_end = current_date + timedelta(days=1)

        reservations_result = await db.execute(
            select(RoomReservation)
            .where(RoomReservation.room_id == room_id)
            .where(
                RoomReservation.status.in_(
                    [
                        ReservationStatus.pending,
                        ReservationStatus.confirmed,
                        ReservationStatus.checked_in,
                    ]
                )
            )
            .where(RoomReservation.start_time >= day_start)
            .where(RoomReservation.start_time < day_end)
            .order_by(RoomReservation.start_time)
        )
        reservations = reservations_result.scalars().all()

        availability_list.append(
            RoomAvailabilityResponse(
                room_id=room.id,
                room_name=room.name,
                date=current_date.strftime("%Y-%m-%d"),
                available_slots=[
                    RoomAvailabilitySlot(
                        start_time=s["start_time"],
                        end_time=s["end_time"],
                        duration_minutes=s["duration_minutes"],
                    )
                    for s in slots
                ],
                reservations=[
                    ReservationBriefResponse(
                        id=r.id,
                        start_time=r.start_time,
                        end_time=r.end_time,
                        status=str(r.status),
                    )
                    for r in reservations
                ],
            )
        )

        current_date += timedelta(days=1)

    return availability_list
