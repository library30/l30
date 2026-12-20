# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Staff room routes: structured deny and accommodation acknowledgement."""

from app.core.logging import get_logger
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ....core.database import get_db
from ....core.rate_limit import limiter
from ....models.room import (
    ReservationStatus,
    Room,
    RoomReservation,
)
from ....models.user import User
from ....schemas.room import (
    AccommodationAcknowledge,
    ReservationDeny,
    ReservationResponse,
)
from ....services import room_service
from ..dependencies import require_staff

logger = get_logger(__name__)

router = APIRouter()


# ============================================================================
# Structured deny + accommodation acknowledgement
# ============================================================================


@router.post("/reservations/{reservation_id:int}/deny", response_model=ReservationResponse)
@limiter.limit("30/minute")
async def deny_reservation(
    request: Request,
    reservation_id: int,
    deny: ReservationDeny,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Staff: deny a pending reservation with a structured rejection code.

    rejection_reason_code is a controlled, content-neutral category
    (RejectionReason); rejection_reason is supplementary free-text notes.
    """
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

    # Get room and patron for notification
    room_result = await db.execute(select(Room).where(Room.id == reservation.room_id))
    room = room_result.scalar_one_or_none()
    patron = None
    if reservation.patron_id:
        patron_result = await db.execute(select(User).where(User.id == reservation.patron_id))
        patron = patron_result.scalar_one_or_none()

    await room_service.reject_reservation(
        db,
        reservation,
        current_user,
        reason=deny.rejection_reason,
        internal_notes=deny.internal_notes,
        rejection_reason_code=deny.rejection_reason_code,
    )

    await db.commit()
    await db.refresh(reservation)

    if room:
        try:
            await room_service.send_approval_notification(
                reservation,
                room,
                approved=False,
                rejection_reason=deny.rejection_reason or deny.rejection_reason_code,
                patron=patron,
            )
        except Exception as e:  # noqa: BLE001  # best-effort notification — main operation already committed
            logger.error(f"Failed to send rejection notification: {e}")

    logger.info(
        "Reservation denied",
        extra={
            "reservation_id": reservation_id,
            "approver_id": current_user.id,
            "rejection_reason_code": deny.rejection_reason_code,
        },
    )

    return ReservationResponse(
        **{k: v for k, v in reservation.__dict__.items() if not k.startswith("_")},
        room_name=room.name if room else None,
        patron_name=f"{patron.first_name} {patron.last_name}"
        if patron
        else reservation.contact_name,
        approver_name=f"{current_user.first_name} {current_user.last_name}",
    )


@router.post("/{reservation_id:int}/acknowledge-accommodation", response_model=ReservationResponse)
@limiter.limit("30/minute")
async def acknowledge_accommodation(
    request: Request,
    reservation_id: int,
    payload: AccommodationAcknowledge,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Staff: acknowledge a patron's accommodation request on a reservation.

    Sets accommodation_acknowledged_at and accommodation_acknowledged_by.
    """
    result = await db.execute(
        select(RoomReservation).where(RoomReservation.id == reservation_id).with_for_update()
    )
    reservation = result.scalar_one_or_none()
    if not reservation:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Reservation not found")

    if not reservation.accommodation_requested:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No accommodation request on this reservation",
        )

    reservation.accommodation_acknowledged_at = datetime.now(timezone.utc)
    reservation.accommodation_acknowledged_by = current_user.id
    if payload.notes:
        # Append to internal_notes rather than overwriting
        prefix = (reservation.internal_notes or "").rstrip()
        sep = "\n\n" if prefix else ""
        reservation.internal_notes = f"{prefix}{sep}[accommodation ack] {payload.notes}"

    await db.commit()
    await db.refresh(reservation)

    room_result = await db.execute(select(Room).where(Room.id == reservation.room_id))
    room = room_result.scalar_one_or_none()
    patron = None
    if reservation.patron_id:
        patron_result = await db.execute(select(User).where(User.id == reservation.patron_id))
        patron = patron_result.scalar_one_or_none()

    logger.info(
        "Accommodation acknowledged",
        extra={"reservation_id": reservation_id, "staff_id": current_user.id},
    )

    return ReservationResponse(
        **{k: v for k, v in reservation.__dict__.items() if not k.startswith("_")},
        room_name=room.name if room else None,
        patron_name=f"{patron.first_name} {patron.last_name}"
        if patron
        else reservation.contact_name,
    )
