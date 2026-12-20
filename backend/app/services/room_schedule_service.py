# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Room scheduled jobs (no-shows, completion, reminders) and availability/utilization stats."""

from app.core.logging import get_logger
from datetime import datetime, timedelta, timezone
from typing import Any
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from ..models.room import (
    ReservationStatus,
    Room,
    RoomReservation,
)
from ..models.user import User
from app.services.room_core_service import (
    NO_SHOW_GRACE_MINUTES,
    REMINDER_HOURS_BEFORE,
    _get_library_timezone,
)
from app.services.room_waitlist_service import notify_waitlist_if_available

logger = get_logger(__name__)


async def process_no_shows(db: AsyncSession) -> int:
    now = datetime.now(timezone.utc)
    no_show_cutoff = now - timedelta(minutes=NO_SHOW_GRACE_MINUTES)

    # Find confirmed reservations that started but weren't checked in
    result = await db.execute(
        select(RoomReservation)
        .where(RoomReservation.status == ReservationStatus.confirmed)
        .where(RoomReservation.start_time <= no_show_cutoff)
        .where(RoomReservation.checked_in_at.is_(None))
        .with_for_update()
    )
    no_shows = result.scalars().all()

    for reservation in no_shows:
        reservation.status = ReservationStatus.no_show

        # Track no-show count for patron (atomic SQL increment)
        if reservation.patron_id:
            await db.execute(
                update(User)
                .where(User.id == reservation.patron_id)
                .values(
                    room_reservation_no_show_count=func.coalesce(
                        User.room_reservation_no_show_count, 0
                    )
                    + 1
                )
            )

        # Notify waitlist when a slot becomes available - room becomes available for walk-ins
        room_result = await db.execute(select(Room).where(Room.id == reservation.room_id))
        room = room_result.scalar_one_or_none()

        if room:
            await notify_waitlist_if_available(
                db, room, reservation.start_time, reservation.end_time
            )

        logger.info(
            f"Marked reservation {reservation.id} as no-show",
            extra={"room_id": reservation.room_id, "patron_id": reservation.patron_id},
        )

    return len(no_shows)


async def complete_finished_reservations(db: AsyncSession) -> int:
    now = datetime.now(timezone.utc)

    result = await db.execute(
        select(RoomReservation)
        .where(RoomReservation.status == ReservationStatus.checked_in)
        .where(RoomReservation.end_time <= now)
        .with_for_update()
    )
    finished = result.scalars().all()

    for reservation in finished:
        reservation.status = ReservationStatus.completed

    return len(finished)


async def get_upcoming_reminders(
    db: AsyncSession,
    hours_ahead: int = REMINDER_HOURS_BEFORE,
) -> list[RoomReservation]:
    now = datetime.now(timezone.utc)
    reminder_window = now + timedelta(hours=hours_ahead)

    result = await db.execute(
        select(RoomReservation)
        .where(RoomReservation.status == ReservationStatus.confirmed)
        .where(RoomReservation.start_time > now)
        .where(RoomReservation.start_time <= reminder_window)
        .where(RoomReservation.reminder_sent_at.is_(None))
    )

    return list(result.scalars().all())


async def get_room_availability_slots(
    db: AsyncSession,
    room: Room,
    date: datetime,
    slot_duration_minutes: int = 30,
) -> list[dict[str, Any]]:
    local_tz = await _get_library_timezone(db)

    # Get operating hours for this day
    day_name = date.strftime("%A").lower()
    if room.operating_hours:
        day_hours = room.operating_hours.get(day_name)
        if not day_hours:
            return []  # Closed this day
        open_time = datetime.strptime(day_hours.get("open", "09:00"), "%H:%M").time()
        close_time = datetime.strptime(day_hours.get("close", "21:00"), "%H:%M").time()
    else:
        # Default hours if not specified
        open_time = datetime.strptime("09:00", "%H:%M").time()
        close_time = datetime.strptime("21:00", "%H:%M").time()

    # Interpret operating hours in library's local timezone, then convert to UTC
    day_start = datetime.combine(date.date(), open_time, tzinfo=local_tz).astimezone(timezone.utc)
    day_end = datetime.combine(date.date(), close_time, tzinfo=local_tz).astimezone(timezone.utc)

    result = await db.execute(
        select(RoomReservation)
        .where(RoomReservation.room_id == room.id)
        .where(
            RoomReservation.status.in_(
                [
                    ReservationStatus.pending,
                    ReservationStatus.confirmed,
                    ReservationStatus.checked_in,
                ]
            )
        )
        .where(RoomReservation.start_time < day_end)
        .where(RoomReservation.end_time > day_start)
        .order_by(RoomReservation.start_time)
    )
    reservations = list(result.scalars().all())

    # Collect free gaps between reservations
    gaps = []
    current_time = day_start

    for reservation in reservations:
        if reservation.start_time > current_time:
            gaps.append((current_time, reservation.start_time))
        current_time = max(current_time, reservation.end_time)

    if current_time < day_end:
        gaps.append((current_time, day_end))

    # Subdivide each gap into bookable slots
    slot_delta = timedelta(minutes=slot_duration_minutes)
    available_slots = []

    for gap_start, gap_end in gaps:
        slot_start = gap_start
        while slot_start + slot_delta <= gap_end:
            slot_end = slot_start + slot_delta
            remaining = int((gap_end - slot_start).total_seconds() / 60)
            available_slots.append(
                {
                    "start_time": slot_start,
                    "end_time": slot_end,
                    "duration_minutes": slot_duration_minutes,
                    "max_available_minutes": remaining,
                }
            )
            slot_start += slot_delta

    return available_slots


async def get_room_utilization_stats(
    db: AsyncSession,
    room_id: int,
    start_date: datetime,
    end_date: datetime,
) -> dict[str, Any]:
    # Count reservations by status
    result = await db.execute(
        select(
            RoomReservation.status,
            func.count(RoomReservation.id),
            func.sum(
                func.extract("epoch", RoomReservation.end_time - RoomReservation.start_time) / 3600
            ),
            func.sum(RoomReservation.attendee_count),
        )
        .where(RoomReservation.room_id == room_id)
        .where(RoomReservation.start_time >= start_date)
        .where(RoomReservation.start_time < end_date)
        .group_by(RoomReservation.status)
    )

    stats = {
        "total_reservations": 0,
        "completed_reservations": 0,
        "cancelled_reservations": 0,
        "no_show_count": 0,
        "total_hours_booked": 0,
        "total_attendees": 0,
    }

    for row in result.all():
        status, count, hours, attendees = row
        stats["total_reservations"] += count or 0
        if status == ReservationStatus.completed:
            stats["completed_reservations"] = count or 0
            stats["total_hours_booked"] = float(hours or 0)
            stats["total_attendees"] = attendees or 0
        elif status == ReservationStatus.cancelled:
            stats["cancelled_reservations"] = count or 0
        elif status == ReservationStatus.no_show:
            stats["no_show_count"] = count or 0

    # Calculate rates
    if stats["total_reservations"] > 0:
        stats["no_show_rate"] = (stats["no_show_count"] / stats["total_reservations"]) * 100
        stats["cancellation_rate"] = (
            stats["cancelled_reservations"] / stats["total_reservations"]
        ) * 100
    else:
        stats["no_show_rate"] = 0
        stats["cancellation_rate"] = 0

    # Calculate utilization (assuming 12-hour days)
    total_days = (end_date - start_date).days or 1
    total_available_hours = total_days * 12  # Assuming 12-hour operating day
    stats["utilization_rate"] = (
        (stats["total_hours_booked"] / total_available_hours) * 100
        if total_available_hours > 0
        else 0
    )

    return stats


async def get_popular_times(
    db: AsyncSession,
    room_id: int | None = None,
    start_date: datetime | None = None,
    end_date: datetime | None = None,
) -> dict[str, Any]:
    query = select(
        func.extract("dow", RoomReservation.start_time).label("day_of_week"),
        func.extract("hour", RoomReservation.start_time).label("hour"),
        func.count(RoomReservation.id),
    ).where(
        RoomReservation.status.in_(
            [
                ReservationStatus.completed,
                ReservationStatus.checked_in,
                ReservationStatus.confirmed,
            ]
        )
    )

    if room_id:
        query = query.where(RoomReservation.room_id == room_id)
    if start_date:
        query = query.where(RoomReservation.start_time >= start_date)
    if end_date:
        query = query.where(RoomReservation.start_time < end_date)

    query = query.group_by("day_of_week", "hour")

    result = await db.execute(query)

    day_names = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]
    by_day = {day: 0 for day in day_names}
    by_hour = {f"{h:02d}": 0 for h in range(24)}

    for row in result.all():
        dow, hour, count = row
        by_day[day_names[int(dow)]] += count
        by_hour[f"{int(hour):02d}"] += count

    peak_day = max(by_day, key=by_day.get)
    peak_hour = max(by_hour, key=by_hour.get)

    return {
        "by_day": by_day,
        "by_hour": by_hour,
        "peak_day": peak_day,
        "peak_hour": peak_hour,
    }
