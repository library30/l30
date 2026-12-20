# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Room waitlist operations."""

from datetime import datetime, timedelta, timezone
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from ..models.room import (
    Room,
    RoomWaitlist,
    RoomWaitlistStatus,
)
from ..models.user import User
from app.services.room_core_service import check_room_availability
from app.services.room_email_service import send_waitlist_notification


async def add_to_waitlist(
    db: AsyncSession,
    room: Room,
    patron: User,
    desired_start_time: datetime,
    desired_end_time: datetime,
    waitlist_duration_days: int = 7,
) -> RoomWaitlist:
    waitlist_entry = RoomWaitlist(
        room_id=room.id,
        patron_id=patron.id,
        desired_start_time=desired_start_time,
        desired_end_time=desired_end_time,
        expires_at=datetime.now(timezone.utc) + timedelta(days=waitlist_duration_days),
    )
    db.add(waitlist_entry)
    return waitlist_entry


async def get_active_waitlist(
    db: AsyncSession,
    room_id: int,
) -> list[RoomWaitlist]:
    result = await db.execute(
        select(RoomWaitlist)
        .where(RoomWaitlist.room_id == room_id)
        .where(RoomWaitlist.status == RoomWaitlistStatus.pending)
        .where(RoomWaitlist.expires_at > datetime.now(timezone.utc))
        .order_by(RoomWaitlist.created_at)
    )
    return list(result.scalars().all())


async def get_waitlist_position(
    db: AsyncSession,
    waitlist_entry: RoomWaitlist,
) -> int:
    result = await db.execute(
        select(func.count(RoomWaitlist.id) + 1)
        .where(RoomWaitlist.room_id == waitlist_entry.room_id)
        .where(RoomWaitlist.status == RoomWaitlistStatus.pending)
        .where(RoomWaitlist.expires_at > datetime.now(timezone.utc))
        .where(RoomWaitlist.created_at < waitlist_entry.created_at)
    )
    position = result.scalar() or 1
    return position


async def notify_waitlist_if_available(
    db: AsyncSession,
    room: Room,
    released_start_time: datetime,
    released_end_time: datetime,
) -> int:
    waitlist = await get_active_waitlist(db, room.id)
    notified_count = 0

    for entry in waitlist:
        # Check if the released slot matches the patron's desired time
        # Allow flexibility: released slot overlaps with desired window
        if (
            released_start_time < entry.desired_end_time
            and released_end_time > entry.desired_start_time
        ):
            # Check if slot is still available
            is_available = await check_room_availability(
                db, room.id, released_start_time, released_end_time
            )

            if is_available:
                entry.status = RoomWaitlistStatus.notified
                entry.notified_at = datetime.now(timezone.utc)

                # Send notification email
                patron_result = await db.execute(select(User).where(User.id == entry.patron_id))
                patron = patron_result.scalar_one_or_none()

                if patron:
                    await send_waitlist_notification(
                        entry, room, patron, released_start_time, released_end_time
                    )
                    notified_count += 1

    return notified_count


async def expire_old_waitlist_entries(db: AsyncSession) -> int:
    now = datetime.now(timezone.utc)
    result = await db.execute(
        select(RoomWaitlist)
        .where(RoomWaitlist.status == RoomWaitlistStatus.pending)
        .where(RoomWaitlist.expires_at <= now)
        .with_for_update()
    )
    expired = result.scalars().all()

    for entry in expired:
        entry.status = RoomWaitlistStatus.expired

    return len(expired)
