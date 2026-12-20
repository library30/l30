# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Room reservation actions: approve, reject, cancel, check in."""

from datetime import datetime, timedelta, timezone
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession
from ..models.room import (
    ReservationStatus,
    Room,
    RoomReservation,
)
from ..models.user import User
from app.services.room_core_service import NO_SHOW_GRACE_MINUTES
from app.services.room_waitlist_service import notify_waitlist_if_available


async def approve_reservation(
    db: AsyncSession,
    reservation: RoomReservation,
    approver: User,
    internal_notes: str | None = None,
) -> RoomReservation:
    reservation.status = ReservationStatus.confirmed
    reservation.approved_by = approver.id
    reservation.approved_at = datetime.now(timezone.utc)
    if internal_notes:
        reservation.internal_notes = internal_notes

    # If this is a parent recurring reservation, approve all children
    if reservation.is_recurring:
        await db.execute(
            text("""
                UPDATE room_reservations
                SET status = :status, approved_by = :approver, approved_at = :approved_at
                WHERE parent_reservation_id = :parent_id AND status = 'pending'
            """),
            {
                "status": ReservationStatus.confirmed.value,
                "approver": approver.id,
                "approved_at": datetime.now(timezone.utc),
                "parent_id": reservation.id,
            },
        )

    return reservation


async def reject_reservation(
    db: AsyncSession,
    reservation: RoomReservation,
    approver: User,
    reason: str | None = None,
    internal_notes: str | None = None,
    rejection_reason_code: str | None = None,
) -> RoomReservation:
    from ..models.room import RejectionReason

    reservation.status = ReservationStatus.rejected
    reservation.approved_by = approver.id
    reservation.approved_at = datetime.now(timezone.utc)
    reservation.rejection_reason = reason
    if rejection_reason_code:
        reservation.rejection_reason_code = RejectionReason(rejection_reason_code)
    if internal_notes:
        reservation.internal_notes = internal_notes

    # If this is a parent recurring reservation, reject all children
    if reservation.is_recurring:
        await db.execute(
            text("""
                UPDATE room_reservations
                SET status = :status, approved_by = :approver, approved_at = :approved_at,
                    rejection_reason = :reason
                WHERE parent_reservation_id = :parent_id AND status = 'pending'
            """),
            {
                "status": ReservationStatus.rejected.value,
                "approver": approver.id,
                "approved_at": datetime.now(timezone.utc),
                "reason": reason,
                "parent_id": reservation.id,
            },
        )

    return reservation


async def cancel_reservation(
    db: AsyncSession,
    reservation: RoomReservation,
    cancelled_by: User | None,
    reason: str | None = None,
    cancel_future_occurrences: bool = False,
) -> RoomReservation:
    reservation.status = ReservationStatus.cancelled
    reservation.cancelled_at = datetime.now(timezone.utc)
    reservation.cancelled_by = cancelled_by.id if cancelled_by else None
    reservation.cancellation_reason = reason

    # Optionally cancel future occurrences of recurring reservation
    if cancel_future_occurrences and reservation.parent_reservation_id:
        now = datetime.now(timezone.utc)
        await db.execute(
            text("""
                UPDATE room_reservations
                SET status = :status, cancelled_at = :cancelled_at, cancelled_by = :cancelled_by,
                    cancellation_reason = :reason
                WHERE parent_reservation_id = :parent_id
                AND start_time > :now
                AND status IN ('pending', 'confirmed')
            """),
            {
                "status": ReservationStatus.cancelled.value,
                "cancelled_at": now,
                "cancelled_by": cancelled_by.id if cancelled_by else None,
                "reason": reason,
                "parent_id": reservation.parent_reservation_id,
                "now": now,
            },
        )

    # Notify waitlisted patrons of the freed time slot
    room_result = await db.execute(select(Room).where(Room.id == reservation.room_id))
    room = room_result.scalar_one_or_none()

    if room:
        await notify_waitlist_if_available(db, room, reservation.start_time, reservation.end_time)

    return reservation


async def check_in_reservation(
    db: AsyncSession,
    reservation: RoomReservation,
) -> RoomReservation:
    if reservation.status != ReservationStatus.confirmed:
        raise ValueError("Only confirmed reservations can be checked in")

    now = datetime.now(timezone.utc)

    # Allow check-in up to 15 minutes early
    earliest_checkin = reservation.start_time - timedelta(minutes=15)
    if now < earliest_checkin:
        raise ValueError(
            "Check-in is not yet available. Please return closer to your reservation time."
        )

    # Check if reservation has already passed the no-show window
    no_show_cutoff = reservation.start_time + timedelta(minutes=NO_SHOW_GRACE_MINUTES)
    if now > no_show_cutoff and reservation.checked_in_at is None:
        raise ValueError("This reservation has expired due to no check-in")

    reservation.status = ReservationStatus.checked_in
    reservation.checked_in_at = now

    return reservation
