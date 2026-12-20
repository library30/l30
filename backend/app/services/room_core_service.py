# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Room availability, buffers, booking rules, and reservation creation."""

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from ..models.room import (
    RecurrencePattern,
    ReservationStatus,
    Room,
    RoomReservation,
    RoomType,
)
from ..models.user import User


async def _get_library_timezone(db: AsyncSession) -> ZoneInfo:
    from ..models.multi_branch import LibrarySystem

    result = await db.execute(select(LibrarySystem.timezone).limit(1))
    tz_str = result.scalar_one_or_none()
    try:
        return ZoneInfo(tz_str) if tz_str else ZoneInfo("America/New_York")
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("America/New_York")


# Constants
NO_SHOW_GRACE_MINUTES = 15  # Minutes after start time before marking as no-show
REMINDER_HOURS_BEFORE = 24  # Hours before reservation to send reminder


async def _get_room_buffers(db: AsyncSession, room_id: int) -> tuple[int, int]:
    row = await db.execute(
        select(Room.setup_buffer_minutes, Room.teardown_buffer_minutes).where(Room.id == room_id)
    )
    res = row.first()
    if not res:
        return (0, 0)
    setup = int(res[0] or 0)
    teardown = int(res[1] or 0)
    return (setup, teardown)


async def check_room_availability(
    db: AsyncSession,
    room_id: int,
    start_time: datetime,
    end_time: datetime,
    exclude_reservation_id: int | None = None,
) -> bool:
    setup, teardown = await _get_room_buffers(db, room_id)

    if setup > 0 or teardown > 0:
        # Expand query window to catch existing reservations whose buffered
        # footprint overlaps with the new reservation's buffered footprint.
        # Both existing and new reservations need [setup] before and [teardown] after.
        effective_start = start_time - timedelta(minutes=setup + teardown)
        effective_end = end_time + timedelta(minutes=setup + teardown)
    else:
        effective_start = start_time
        effective_end = end_time

    query = (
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
        # Check for overlapping time ranges (buffer-expanded if applicable)
        .where(
            and_(
                RoomReservation.start_time < effective_end,
                RoomReservation.end_time > effective_start,
            )
        )
    )

    if exclude_reservation_id:
        query = query.where(RoomReservation.id != exclude_reservation_id)

    result = await db.execute(query)
    conflicting = result.scalars().first()

    return conflicting is None


async def get_conflicting_reservations(
    db: AsyncSession,
    room_id: int,
    start_time: datetime,
    end_time: datetime,
    exclude_reservation_id: int | None = None,
) -> list[RoomReservation]:
    setup, teardown = await _get_room_buffers(db, room_id)
    if setup > 0 or teardown > 0:
        # Expand query window to catch existing reservations whose buffered
        # footprint overlaps with the new reservation's buffered footprint.
        # Both existing and new reservations need [setup] before and [teardown] after.
        effective_start = start_time - timedelta(minutes=setup + teardown)
        effective_end = end_time + timedelta(minutes=setup + teardown)
    else:
        effective_start = start_time
        effective_end = end_time

    query = (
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
        .where(
            and_(
                RoomReservation.start_time < effective_end,
                RoomReservation.end_time > effective_start,
            )
        )
    )

    if exclude_reservation_id:
        query = query.where(RoomReservation.id != exclude_reservation_id)

    result = await db.execute(query)
    return list(result.scalars().all())


async def count_patron_room_bookings_last_30_days(
    db: AsyncSession,
    patron_id: int,
    room_id: int,
) -> int:
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(days=30)
    result = await db.execute(
        select(func.count(RoomReservation.id))
        .where(RoomReservation.patron_id == patron_id)
        .where(RoomReservation.room_id == room_id)
        .where(RoomReservation.start_time >= cutoff)
        .where(
            RoomReservation.status.in_(
                [
                    ReservationStatus.pending,
                    ReservationStatus.confirmed,
                    ReservationStatus.checked_in,
                ]
            )
        )
    )
    return int(result.scalar() or 0)


async def validate_reservation_rules(
    db: AsyncSession,
    room: Room,
    start_time: datetime,
    end_time: datetime,
    user: User | None = None,
    exclude_reservation_id: int | None = None,
) -> list[str]:
    errors = []
    now = datetime.now(timezone.utc)

    # Ensure start_time and end_time are timezone-aware
    if start_time.tzinfo is None:
        start_time = start_time.replace(tzinfo=timezone.utc)
    if end_time.tzinfo is None:
        end_time = end_time.replace(tzinfo=timezone.utc)

    # Check if room is active
    if not room.is_active:
        errors.append("This room is not available for reservations")
        return errors

    # Check duration
    duration_minutes = (end_time - start_time).total_seconds() / 60
    if duration_minutes < room.min_duration_minutes:
        errors.append(f"Minimum reservation duration is {room.min_duration_minutes} minutes")
    if duration_minutes > room.max_duration_minutes:
        errors.append(f"Maximum reservation duration is {room.max_duration_minutes} minutes")

    # Check advance booking time
    if start_time < now:
        errors.append("Cannot book in the past")
    else:
        hours_until = (start_time - now).total_seconds() / 3600
        if hours_until < room.min_advance_hours:
            errors.append(
                f"Reservations must be made at least {room.min_advance_hours} hours in advance"
            )

        days_until = (start_time.date() - now.date()).days
        if days_until > room.advance_booking_days:
            errors.append(f"Cannot book more than {room.advance_booking_days} days in advance")

    # Check operating hours if defined
    if room.operating_hours:
        # Convert UTC times to library local time for operating hours comparison
        local_tz = await _get_library_timezone(db)
        local_start = start_time.astimezone(local_tz)
        local_end = end_time.astimezone(local_tz)

        day_name = local_start.strftime("%A").lower()
        day_hours = room.operating_hours.get(day_name)

        if not day_hours:
            errors.append(f"Room is closed on {local_start.strftime('%A')}")
        else:
            open_time = datetime.strptime(day_hours.get("open", "00:00"), "%H:%M").time()
            close_time = datetime.strptime(day_hours.get("close", "23:59"), "%H:%M").time()

            if local_start.time() < open_time:
                errors.append(f"Room opens at {day_hours['open']}")
            if local_end.time() > close_time:
                errors.append(f"Room closes at {day_hours['close']}")

    # Check patron-specific rules if user provided
    if user:
        # Check 1 reservation per day rule for patrons
        same_day_query = (
            select(RoomReservation)
            .where(RoomReservation.patron_id == user.id)
            .where(
                RoomReservation.status.in_(
                    [
                        ReservationStatus.pending,
                        ReservationStatus.confirmed,
                        ReservationStatus.checked_in,
                    ]
                )
            )
            .where(func.date(RoomReservation.start_time) == start_time.date())
        )

        if exclude_reservation_id:
            same_day_query = same_day_query.where(RoomReservation.id != exclude_reservation_id)

        result = await db.execute(same_day_query)
        existing_today = result.scalar_one_or_none()

        if existing_today:
            errors.append(
                "You already have a reservation for this day. Maximum 1 reservation per day per patron."
            )

    return errors


async def create_reservation(
    db: AsyncSession,
    room: Room,
    patron: User | None,
    start_time: datetime,
    end_time: datetime,
    purpose: str | None = None,
    attendee_count: int = 1,
    equipment_requested: list[str] | None = None,
    contact_name: str | None = None,
    contact_email: str | None = None,
    contact_phone: str | None = None,
    is_recurring: bool = False,
    recurrence_pattern: str | None = None,
    recurrence_end_date: datetime | None = None,
    accommodation_requested: bool = False,
    accommodation_details: str | None = None,
    policy_acknowledged: bool = False,
) -> RoomReservation:
    # Determine initial status based on room type
    if room.requires_approval or room.room_type in [RoomType.meeting_room, RoomType.event_space]:
        initial_status = ReservationStatus.pending
    else:
        initial_status = ReservationStatus.confirmed

    # For recurring reservations, always require approval
    if is_recurring:
        initial_status = ReservationStatus.pending

    now_utc = datetime.now(timezone.utc)
    reservation = RoomReservation(
        room_id=room.id,
        patron_id=patron.id if patron else None,
        start_time=start_time,
        end_time=end_time,
        status=initial_status,
        purpose=purpose,
        attendee_count=attendee_count,
        equipment_requested=equipment_requested or [],
        contact_name=contact_name
        or (f"{patron.first_name} {patron.last_name}" if patron else None),
        contact_email=contact_email or (patron.email if patron else None),
        contact_phone=contact_phone,
        is_recurring=is_recurring or False,
        is_staff_override=False,
        recurrence_pattern=RecurrencePattern(recurrence_pattern) if recurrence_pattern else None,
        recurrence_end_date=recurrence_end_date,
        accommodation_requested=bool(accommodation_requested),
        accommodation_details=accommodation_details,
        policy_acknowledged=bool(policy_acknowledged),
        policy_acknowledged_at=now_utc if policy_acknowledged else None,
    )

    db.add(reservation)
    await db.flush()

    # If auto-approved, mark approval time
    if initial_status == ReservationStatus.confirmed:
        reservation.approved_at = datetime.now(timezone.utc)

    return reservation


async def create_recurring_reservations(
    db: AsyncSession,
    parent_reservation: RoomReservation,
    room: Room,
) -> list[RoomReservation]:
    if not parent_reservation.is_recurring or not parent_reservation.recurrence_pattern:
        return []

    child_reservations = []
    current_date = parent_reservation.start_time
    end_date = parent_reservation.recurrence_end_date
    duration = parent_reservation.end_time - parent_reservation.start_time

    # Determine interval based on pattern
    if parent_reservation.recurrence_pattern == RecurrencePattern.daily:
        interval = timedelta(days=1)
    elif parent_reservation.recurrence_pattern == RecurrencePattern.weekly:
        interval = timedelta(weeks=1)
    elif parent_reservation.recurrence_pattern == RecurrencePattern.biweekly:
        interval = timedelta(weeks=2)
    elif parent_reservation.recurrence_pattern == RecurrencePattern.monthly:
        interval = timedelta(days=30)  # Approximate
    else:
        return []

    # Skip the first occurrence (already created as parent)
    current_date += interval

    while current_date <= end_date:
        child_start = current_date
        child_end = current_date + duration

        # Check availability for this occurrence
        is_available = await check_room_availability(db, room.id, child_start, child_end)

        if is_available:
            child = RoomReservation(
                room_id=room.id,
                patron_id=parent_reservation.patron_id,
                start_time=child_start,
                end_time=child_end,
                status=ReservationStatus.pending,
                purpose=parent_reservation.purpose,
                attendee_count=parent_reservation.attendee_count,
                equipment_requested=parent_reservation.equipment_requested,
                contact_name=parent_reservation.contact_name,
                contact_email=parent_reservation.contact_email,
                contact_phone=parent_reservation.contact_phone,
                is_recurring=False,  # Children are not marked as recurring
                parent_reservation_id=parent_reservation.id,
            )
            db.add(child)
            child_reservations.append(child)

        current_date += interval

    return child_reservations
