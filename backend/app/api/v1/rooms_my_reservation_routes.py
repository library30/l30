# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Rooms routes: a patron's own reservations."""

from app.core.logging import get_logger
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ...core.database import get_db
from ...core.pagination_config import PaginationDefaults
from ...core.rate_limit import limiter
from ...models.room import (
    ReservationStatus,
    Room,
    RoomReservation,
)
from ...models.user import User
from ...schemas.room import (
    ReservationCreate,
    ReservationListResponse,
    ReservationResponse,
)
from ...services import room_service
from .auth import get_current_user

logger = get_logger(__name__)

router = APIRouter()


# ============================================================================
# Patron Reservation Management
# ============================================================================


@router.get("/my/reservations", response_model=ReservationListResponse)
@limiter.limit("60/minute")
async def get_my_reservations(
    request: Request,
    status_filter: str | None = Query(None, description="Filter by status"),
    upcoming_only: bool = Query(True, description="Only show upcoming reservations"),
    page: int = Query(1, ge=1),
    per_page: int = Query(
        PaginationDefaults.DEFAULT_PAGE_SIZE, ge=1, le=PaginationDefaults.MAX_PAGE_SIZE
    ),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get the current user's room reservations."""
    query = select(RoomReservation).where(RoomReservation.patron_id == current_user.id)
    count_query = select(func.count(RoomReservation.id)).where(
        RoomReservation.patron_id == current_user.id
    )

    if status_filter:
        try:
            status_enum = ReservationStatus(status_filter)
            query = query.where(RoomReservation.status == status_enum)
            count_query = count_query.where(RoomReservation.status == status_enum)
        except ValueError:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid status. Valid values: {[s.value for s in ReservationStatus]}",
            ) from None

    if upcoming_only:
        now = datetime.now(timezone.utc)
        query = query.where(RoomReservation.start_time >= now)
        count_query = count_query.where(RoomReservation.start_time >= now)

    # Get total count
    total_result = await db.execute(count_query)
    total = total_result.scalar() or 0

    # Get paginated results
    offset = (page - 1) * per_page
    query = query.offset(offset).limit(per_page).order_by(RoomReservation.start_time)

    result = await db.execute(query)
    reservations = result.scalars().all()

    # Get room names
    room_ids = {r.room_id for r in reservations}
    rooms_result = await db.execute(select(Room).where(Room.id.in_(room_ids)))
    rooms_map = {r.id: r for r in rooms_result.scalars().all()}

    items = []
    for r in reservations:
        room = rooms_map.get(r.room_id)
        items.append(
            ReservationResponse(
                **{k: v for k, v in r.__dict__.items() if not k.startswith("_")},
                room_name=room.name if room else None,
                patron_name=f"{current_user.first_name} {current_user.last_name}",
            )
        )

    return ReservationListResponse(
        items=items,
        total=total,
        page=page,
        per_page=per_page,
    )


@router.get("/my/reservations/{reservation_id}", response_model=ReservationResponse)
@limiter.limit("60/minute")
async def get_my_reservation(
    request: Request,
    reservation_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get details of a specific reservation owned by the current user."""
    result = await db.execute(
        select(RoomReservation)
        .where(RoomReservation.id == reservation_id)
        .where(RoomReservation.patron_id == current_user.id)
    )
    reservation = result.scalar_one_or_none()
    if not reservation:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Reservation not found")

    # Get room
    room_result = await db.execute(select(Room).where(Room.id == reservation.room_id))
    room = room_result.scalar_one_or_none()

    return ReservationResponse(
        **{k: v for k, v in reservation.__dict__.items() if not k.startswith("_")},
        room_name=room.name if room else None,
        patron_name=f"{current_user.first_name} {current_user.last_name}",
    )


@router.put("/my/reservations/{reservation_id}", response_model=ReservationResponse)
@limiter.limit("10/minute")
async def update_my_reservation(
    request: Request,
    reservation_id: int,
    update_data: ReservationCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Update a reservation owned by the current user.

    Only pending or confirmed reservations can be modified.
    Modifying a confirmed meeting room reservation will set it back to pending.
    """
    result = await db.execute(
        select(RoomReservation)
        .where(RoomReservation.id == reservation_id)
        .where(RoomReservation.patron_id == current_user.id)
        .with_for_update()
    )
    reservation = result.scalar_one_or_none()
    if not reservation:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Reservation not found")

    if reservation.status not in [ReservationStatus.pending, ReservationStatus.confirmed]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only pending or confirmed reservations can be modified",
        )

    # Get room
    room_result = await db.execute(
        select(Room).where(Room.id == reservation.room_id).with_for_update()
    )
    room = room_result.scalar_one_or_none()
    if not room:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Room not found")

    # Validate new times if changed
    new_start = update_data.start_time or reservation.start_time
    new_end = update_data.end_time or reservation.end_time

    if new_start != reservation.start_time or new_end != reservation.end_time:
        validation_errors = await room_service.validate_reservation_rules(
            db, room, new_start, new_end, current_user
        )
        if validation_errors:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail="; ".join(validation_errors)
            )

        # Check availability (excluding current reservation)
        is_available = await room_service.check_room_availability(
            db, room.id, new_start, new_end, exclude_reservation_id=reservation_id
        )
        if not is_available:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Room is not available for the requested time",
            )

        reservation.start_time = new_start
        reservation.end_time = new_end

        # If room requires approval, set back to pending
        if room.requires_approval and reservation.status == ReservationStatus.confirmed:
            reservation.status = ReservationStatus.pending
            reservation.approved_by = None
            reservation.approved_at = None

    # Update other fields
    if update_data.purpose is not None:
        reservation.purpose = update_data.purpose
    if update_data.attendee_count is not None:
        if update_data.attendee_count > room.capacity:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Attendee count exceeds room capacity ({room.capacity})",
            )
        reservation.attendee_count = update_data.attendee_count
    if update_data.equipment_requested is not None:
        reservation.equipment_requested = update_data.equipment_requested
    if update_data.contact_name is not None:
        reservation.contact_name = update_data.contact_name
    if update_data.contact_email is not None:
        reservation.contact_email = update_data.contact_email
    if update_data.contact_phone is not None:
        reservation.contact_phone = update_data.contact_phone

    await db.commit()
    await db.refresh(reservation)

    logger.info(
        "Reservation updated by patron",
        extra={"reservation_id": reservation_id, "patron_id": current_user.id},
    )

    return ReservationResponse(
        **{k: v for k, v in reservation.__dict__.items() if not k.startswith("_")},
        room_name=room.name,
        patron_name=f"{current_user.first_name} {current_user.last_name}",
    )


@router.delete("/my/reservations/{reservation_id}", status_code=status.HTTP_204_NO_CONTENT)
@limiter.limit("10/minute")
async def cancel_my_reservation(
    request: Request,
    reservation_id: int,
    reason: str | None = Query(None, max_length=500),
    cancel_future: bool = Query(
        False, description="Cancel future occurrences of recurring reservation"
    ),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Cancel a reservation owned by the current user.

    For recurring reservations, optionally cancel all future occurrences.
    """
    result = await db.execute(
        select(RoomReservation)
        .where(RoomReservation.id == reservation_id)
        .where(RoomReservation.patron_id == current_user.id)
        .with_for_update()
    )
    reservation = result.scalar_one_or_none()
    if not reservation:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Reservation not found")

    if reservation.status not in (ReservationStatus.pending, ReservationStatus.confirmed):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Only pending or confirmed reservations can be cancelled (current status: '{reservation.status}')",
        )

    # Get room for email
    room_result = await db.execute(select(Room).where(Room.id == reservation.room_id))
    room = room_result.scalar_one_or_none()

    # Cancel the reservation
    await room_service.cancel_reservation(
        db, reservation, current_user, reason, cancel_future_occurrences=cancel_future
    )

    await db.commit()

    # Send cancellation email
    if room:
        try:
            await room_service.send_cancellation_notification(
                reservation, room, cancelled_by_staff=False, reason=reason, patron=current_user
            )
        except Exception as e:  # noqa: BLE001  # best-effort cancellation email — reservation already cancelled
            logger.error(f"Failed to send cancellation email: {e}")

    logger.info(
        "Reservation cancelled by patron",
        extra={"reservation_id": reservation_id, "patron_id": current_user.id},
    )

    return None


@router.post("/my/reservations/{reservation_id}/check-in", response_model=ReservationResponse)
@limiter.limit("10/minute")
async def check_in_to_reservation(
    request: Request,
    reservation_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Check in to a confirmed reservation.

    Check-in is available starting 15 minutes before the reservation start time.
    Reservations not checked in within 15 minutes of start time will be marked as no-show.
    """
    result = await db.execute(
        select(RoomReservation)
        .where(RoomReservation.id == reservation_id)
        .where(RoomReservation.patron_id == current_user.id)
        .with_for_update()
    )
    reservation = result.scalar_one_or_none()
    if not reservation:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Reservation not found")

    try:
        await room_service.check_in_reservation(db, reservation)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)) from e

    await db.commit()
    await db.refresh(reservation)

    # Get room
    room_result = await db.execute(select(Room).where(Room.id == reservation.room_id))
    room = room_result.scalar_one_or_none()

    logger.info(
        "Patron checked in to reservation",
        extra={"reservation_id": reservation_id, "patron_id": current_user.id},
    )

    return ReservationResponse(
        **{k: v for k, v in reservation.__dict__.items() if not k.startswith("_")},
        room_name=room.name if room else None,
        patron_name=f"{current_user.first_name} {current_user.last_name}",
    )
