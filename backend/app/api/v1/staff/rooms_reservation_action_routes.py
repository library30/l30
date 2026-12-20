# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Staff room reservation actions: approve, cancel, override booking, check-in."""

from app.core.logging import get_logger
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ....core.database import get_db
from ....core.shortcuts import get_or_404
from ....core.rate_limit import limiter
from ....models.room import (
    ReservationStatus,
    Room,
    RoomReservation,
)
from ....models.user import User
from ....schemas.room import (
    ReservationApproval,
    ReservationCancellation,
    ReservationResponse,
    StaffOverrideCreate,
)
from ....services import room_service
from ..dependencies import require_staff

logger = get_logger(__name__)

router = APIRouter()


@router.post("/reservations/{reservation_id:int}/approve", response_model=ReservationResponse)
@limiter.limit("30/minute")
async def approve_reservation(
    request: Request,
    reservation_id: int,
    approval: ReservationApproval,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Approve or reject a pending reservation."""
    result = await db.execute(
        select(RoomReservation).where(RoomReservation.id == reservation_id).with_for_update()
    )
    reservation = result.scalar_one_or_none()
    if not reservation:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Reservation not found")

    if reservation.status != ReservationStatus.pending:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Reservation is not pending (current status: {reservation.status})",
        )

    # Get room for email
    room_result = await db.execute(select(Room).where(Room.id == reservation.room_id))
    room = room_result.scalar_one_or_none()

    # Get patron
    patron = None
    if reservation.patron_id:
        patron_result = await db.execute(select(User).where(User.id == reservation.patron_id))
        patron = patron_result.scalar_one_or_none()

    if approval.approved:
        # Check for conflicts before approving
        is_available = await room_service.check_room_availability(
            db,
            reservation.room_id,
            reservation.start_time,
            reservation.end_time,
            exclude_reservation_id=reservation_id,
        )
        if not is_available:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Cannot approve: conflicting reservation exists for this time slot",
            )

        await room_service.approve_reservation(
            db, reservation, current_user, approval.internal_notes
        )
        logger.info(
            "Reservation approved",
            extra={"reservation_id": reservation_id, "approver_id": current_user.id},
        )
    else:
        if not approval.rejection_reason_code:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="rejection_reason_code is required when rejecting a reservation",
            )
        await room_service.reject_reservation(
            db,
            reservation,
            current_user,
            reason=approval.rejection_reason,
            internal_notes=approval.internal_notes,
            rejection_reason_code=approval.rejection_reason_code,
        )
        logger.info(
            "Reservation rejected",
            extra={
                "reservation_id": reservation_id,
                "approver_id": current_user.id,
                "reason": approval.rejection_reason,
            },
        )

    await db.commit()
    await db.refresh(reservation)

    # Send approval/rejection notification
    if room:
        try:
            await room_service.send_approval_notification(
                reservation, room, approval.approved, approval.rejection_reason, patron
            )
        except Exception as e:  # noqa: BLE001  # best-effort notification — main operation already committed
            logger.error(f"Failed to send approval notification: {e}")

    return ReservationResponse(
        **{k: v for k, v in reservation.__dict__.items() if not k.startswith("_")},
        room_name=room.name if room else None,
        patron_name=f"{patron.first_name} {patron.last_name}"
        if patron
        else reservation.contact_name,
        approver_name=f"{current_user.first_name} {current_user.last_name}",
    )


@router.post("/reservations/{reservation_id:int}/cancel", response_model=ReservationResponse)
@limiter.limit("30/minute")
async def staff_cancel_reservation(
    request: Request,
    reservation_id: int,
    cancellation: ReservationCancellation,
    cancel_future: bool = Query(False, description="Cancel future occurrences"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Cancel a reservation on behalf of the patron."""
    result = await db.execute(
        select(RoomReservation).where(RoomReservation.id == reservation_id).with_for_update()
    )
    reservation = result.scalar_one_or_none()
    if not reservation:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Reservation not found")

    if reservation.status in [ReservationStatus.cancelled, ReservationStatus.completed]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cannot cancel reservation with status '{reservation.status}'",
        )

    # Get room and patron for email
    room_result = await db.execute(select(Room).where(Room.id == reservation.room_id))
    room = room_result.scalar_one_or_none()

    patron = None
    if reservation.patron_id:
        patron_result = await db.execute(select(User).where(User.id == reservation.patron_id))
        patron = patron_result.scalar_one_or_none()

    await room_service.cancel_reservation(
        db, reservation, current_user, cancellation.reason, cancel_future_occurrences=cancel_future
    )

    await db.commit()
    await db.refresh(reservation)

    # Send cancellation email
    if room:
        try:
            await room_service.send_cancellation_notification(
                reservation,
                room,
                cancelled_by_staff=True,
                reason=cancellation.reason,
                patron=patron,
            )
        except Exception as e:  # noqa: BLE001  # best-effort notification — main operation already committed
            logger.error(f"Failed to send cancellation notification: {e}")

    logger.info(
        "Reservation cancelled by staff",
        extra={
            "reservation_id": reservation_id,
            "staff_id": current_user.id,
            "reason": cancellation.reason,
        },
    )

    return ReservationResponse(
        **{k: v for k, v in reservation.__dict__.items() if not k.startswith("_")},
        room_name=room.name if room else None,
        patron_name=f"{patron.first_name} {patron.last_name}"
        if patron
        else reservation.contact_name,
    )


@router.post(
    "/reservations/override",
    response_model=ReservationResponse,
    status_code=status.HTTP_201_CREATED,
)
@limiter.limit("10/minute")
async def create_override_booking(
    request: Request,
    override: StaffOverrideCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """
    Create a staff override booking that bypasses normal availability checks.

    Use for emergency situations, priority bookings, or administrative needs.
    Existing conflicting reservations will be automatically cancelled.
    """
    # Get room
    room_result = await db.execute(
        select(Room).where(Room.id == override.room_id).with_for_update()
    )
    room = room_result.scalar_one_or_none()
    if not room:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Room not found")

    # Get patron if specified
    patron = None
    if override.patron_id:
        patron = await get_or_404(db, User, override.patron_id, "Patron not found")

    # Find and cancel conflicting reservations
    conflicts = await room_service.get_conflicting_reservations(
        db, room.id, override.start_time, override.end_time
    )

    for conflict in conflicts:
        conflict.status = ReservationStatus.cancelled
        conflict.cancelled_at = datetime.now(timezone.utc)
        conflict.cancelled_by = current_user.id
        conflict.cancellation_reason = (
            f"Cancelled due to staff override booking: {override.override_reason}"
        )

        # Send cancellation notification for displaced reservations
        conflict_patron = None
        if conflict.patron_id:
            conflict_patron_result = await db.execute(
                select(User).where(User.id == conflict.patron_id)
            )
            conflict_patron = conflict_patron_result.scalar_one_or_none()

        try:
            await room_service.send_cancellation_notification(
                conflict,
                room,
                cancelled_by_staff=True,
                reason="Your reservation has been cancelled to accommodate a priority booking.",
                patron=conflict_patron,
            )
        except Exception as e:  # noqa: BLE001  # best-effort notification — main operation already committed
            logger.error(f"Failed to send cancellation notification: {e}")

    # Create the override booking
    reservation = RoomReservation(
        room_id=room.id,
        patron_id=override.patron_id,
        start_time=override.start_time,
        end_time=override.end_time,
        status=ReservationStatus.confirmed,
        purpose=override.purpose,
        attendee_count=1,
        contact_name=override.contact_name
        or (
            f"{patron.first_name} {patron.last_name}"
            if patron
            else f"{current_user.first_name} {current_user.last_name}"
        ),
        contact_email=override.contact_email or (patron.email if patron else current_user.email),
        is_staff_override=True,
        override_reason=override.override_reason,
        approved_by=current_user.id,
        approved_at=datetime.now(timezone.utc),
        internal_notes=override.internal_notes,
    )

    db.add(reservation)
    await db.commit()
    await db.refresh(reservation)

    logger.info(
        "Staff override booking created",
        extra={
            "reservation_id": reservation.id,
            "staff_id": current_user.id,
            "conflicts_cancelled": len(conflicts),
            "reason": override.override_reason,
        },
    )

    return ReservationResponse(
        **{k: v for k, v in reservation.__dict__.items() if not k.startswith("_")},
        room_name=room.name,
        patron_name=f"{patron.first_name} {patron.last_name}" if patron else override.contact_name,
        approver_name=f"{current_user.first_name} {current_user.last_name}",
    )


@router.post("/reservations/{reservation_id:int}/check-in", response_model=ReservationResponse)
@limiter.limit("30/minute")
async def staff_check_in_patron(
    request: Request,
    reservation_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Check in a patron for their reservation (staff action)."""
    result = await db.execute(
        select(RoomReservation).where(RoomReservation.id == reservation_id).with_for_update()
    )
    reservation = result.scalar_one_or_none()
    if not reservation:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Reservation not found")

    if reservation.status != ReservationStatus.confirmed:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cannot check in reservation with status '{reservation.status}'",
        )

    reservation.status = ReservationStatus.checked_in
    reservation.checked_in_at = datetime.now(timezone.utc)

    await db.commit()
    await db.refresh(reservation)

    # Get room
    room_result = await db.execute(select(Room).where(Room.id == reservation.room_id))
    room = room_result.scalar_one_or_none()

    logger.info(
        "Staff checked in patron",
        extra={"reservation_id": reservation_id, "staff_id": current_user.id},
    )

    return ReservationResponse(
        **{k: v for k, v in reservation.__dict__.items() if not k.startswith("_")},
        room_name=room.name if room else None,
    )
