# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Room-specific routes (/{room_id}); included after every literal path."""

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
from ...schemas.room import (
    ReservationBriefResponse,
    RoomAvailabilityResponse,
    RoomAvailabilitySlot,
    RoomResponse,
)
from ...services import room_service
from .rooms_helpers import _room_response

router = APIRouter()


# ============================================================================
# Room-specific routes (/{room_id} must come after all literal paths)
# ============================================================================


@router.get("/{room_id}", response_model=RoomResponse)
@limiter.limit("120/minute")
async def get_room(
    request: Request,
    room_id: int,
    lang: str | None = Query(None, max_length=10),
    db: AsyncSession = Depends(get_db),
):
    """Get details for a specific room."""
    result = await db.execute(select(Room).where(Room.id == room_id).where(Room.is_active == True))
    room = result.scalar_one_or_none()
    if not room:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Room not found")

    return _room_response(room, lang)


@router.get("/{room_id}/availability", response_model=RoomAvailabilityResponse)
@limiter.limit("60/minute")
async def get_room_availability(
    request: Request,
    room_id: int,
    date: str = Query(..., description="Date in YYYY-MM-DD format"),
    db: AsyncSession = Depends(get_db),
):
    """
    Get availability calendar for a room on a specific date.

    Returns available time slots and existing reservations.
    """
    # Validate date format
    try:
        check_date = datetime.strptime(date, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid date format. Use YYYY-MM-DD"
        ) from None

    # Check date is not in the past
    today = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    if check_date < today:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot check availability for past dates",
        )

    # Get room
    result = await db.execute(select(Room).where(Room.id == room_id).where(Room.is_active == True))
    room = result.scalar_one_or_none()
    if not room:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Room not found")

    # Check advance booking limit
    max_date = today + timedelta(days=room.advance_booking_days)
    if check_date > max_date:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cannot check availability more than {room.advance_booking_days} days in advance",
        )

    # Get available slots
    slots = await room_service.get_room_availability_slots(db, room, check_date)

    # Get reservations for this date (for display)
    day_start = check_date
    day_end = check_date + timedelta(days=1)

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

    return RoomAvailabilityResponse(
        room_id=room.id,
        room_name=room.name,
        date=date,
        available_slots=[
            RoomAvailabilitySlot(
                start_time=s["start_time"],
                end_time=s["end_time"],
                duration_minutes=s["duration_minutes"],
                max_available_minutes=s.get("max_available_minutes"),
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


@router.get("/{room_id}/availability/week", response_model=list[RoomAvailabilityResponse])
@limiter.limit("30/minute")
async def get_room_availability_week(
    request: Request,
    room_id: int,
    start_date: str = Query(..., description="Start date in YYYY-MM-DD format"),
    db: AsyncSession = Depends(get_db),
):
    """
    Get availability calendar for a room for a week starting from the given date.
    """
    try:
        check_date = datetime.strptime(start_date, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid date format. Use YYYY-MM-DD"
        ) from None

    today = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    if check_date < today:
        check_date = today

    result = await db.execute(select(Room).where(Room.id == room_id).where(Room.is_active == True))
    room = result.scalar_one_or_none()
    if not room:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Room not found")

    availability_list = []
    for i in range(7):
        current_date = check_date + timedelta(days=i)

        # Skip dates beyond advance booking limit
        max_date = today + timedelta(days=room.advance_booking_days)
        if current_date > max_date:
            break

        slots = await room_service.get_room_availability_slots(db, room, current_date)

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

    return availability_list
