# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Staff room report routes: utilization, popular times, no-shows; plus single equipment lookup."""

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import func, select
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
    NoShowReport,
    PopularTimesReport,
    RoomUtilizationReport,
)
from ....services import room_service
from ..dependencies import require_staff

router = APIRouter()


# ============================================================================
# Reports
# ============================================================================


@router.get("/reports/utilization", response_model=list[RoomUtilizationReport])
@limiter.limit("30/minute")
async def get_utilization_report(
    request: Request,
    start_date: str = Query(..., description="Start date YYYY-MM-DD"),
    end_date: str = Query(..., description="End date YYYY-MM-DD"),
    room_id: int | None = Query(None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Get room utilization report."""
    try:
        start = datetime.strptime(start_date, "%Y-%m-%d").replace(tzinfo=timezone.utc)
        end = datetime.strptime(end_date, "%Y-%m-%d").replace(tzinfo=timezone.utc) + timedelta(
            days=1
        )
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid date format. Use YYYY-MM-DD"
        ) from None

    # Get rooms
    room_query = select(Room).where(Room.is_active == True)
    if room_id:
        room_query = room_query.where(Room.id == room_id)

    rooms_result = await db.execute(room_query)
    rooms = rooms_result.scalars().all()

    reports = []
    for room in rooms:
        stats = await room_service.get_room_utilization_stats(db, room.id, start, end)

        avg_duration = 0
        avg_attendees = 0
        if stats["completed_reservations"] > 0:
            avg_duration = (stats["total_hours_booked"] * 60) / stats["completed_reservations"]
            avg_attendees = stats["total_attendees"] / stats["completed_reservations"]

        reports.append(
            RoomUtilizationReport(
                room_id=room.id,
                room_name=room.name,
                period_start=start,
                period_end=end,
                total_reservations=stats["total_reservations"],
                completed_reservations=stats["completed_reservations"],
                cancelled_reservations=stats["cancelled_reservations"],
                no_show_count=stats["no_show_count"],
                no_show_rate=stats["no_show_rate"],
                total_hours_available=(end - start).days * 12,  # Assuming 12-hour days
                total_hours_booked=stats["total_hours_booked"],
                utilization_rate=stats["utilization_rate"],
                average_booking_duration_minutes=avg_duration,
                total_attendees=stats["total_attendees"],
                average_attendees_per_booking=avg_attendees,
            )
        )

    return reports


@router.get("/reports/popular-times", response_model=PopularTimesReport)
@limiter.limit("30/minute")
async def get_popular_times_report(
    request: Request,
    start_date: str = Query(..., description="Start date YYYY-MM-DD"),
    end_date: str = Query(..., description="End date YYYY-MM-DD"),
    room_id: int | None = Query(None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Get popular booking times report."""
    try:
        start = datetime.strptime(start_date, "%Y-%m-%d").replace(tzinfo=timezone.utc)
        end = datetime.strptime(end_date, "%Y-%m-%d").replace(tzinfo=timezone.utc) + timedelta(
            days=1
        )
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid date format. Use YYYY-MM-DD"
        ) from None

    stats = await room_service.get_popular_times(db, room_id, start, end)

    # Get room name if specified
    room_name = None
    if room_id:
        room_result = await db.execute(select(Room).where(Room.id == room_id))
        room = room_result.scalar_one_or_none()
        room_name = room.name if room else None

    return PopularTimesReport(
        room_id=room_id,
        room_name=room_name,
        day_of_week=stats["by_day"],
        hourly_distribution=stats["by_hour"],
        peak_hour=stats["peak_hour"],
        peak_day=stats["peak_day"],
    )


@router.get("/reports/no-shows", response_model=NoShowReport)
@limiter.limit("30/minute")
async def get_no_show_report(
    request: Request,
    start_date: str = Query(..., description="Start date YYYY-MM-DD"),
    end_date: str = Query(..., description="End date YYYY-MM-DD"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Get no-show pattern report."""
    try:
        start = datetime.strptime(start_date, "%Y-%m-%d").replace(tzinfo=timezone.utc)
        end = datetime.strptime(end_date, "%Y-%m-%d").replace(tzinfo=timezone.utc) + timedelta(
            days=1
        )
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid date format. Use YYYY-MM-DD"
        ) from None

    # Get total reservations and no-shows
    total_result = await db.execute(
        select(func.count(RoomReservation.id))
        .where(RoomReservation.start_time >= start)
        .where(RoomReservation.start_time < end)
        .where(
            RoomReservation.status.in_(
                [
                    ReservationStatus.completed,
                    ReservationStatus.no_show,
                    ReservationStatus.checked_in,
                ]
            )
        )
    )
    total = total_result.scalar() or 0

    no_show_result = await db.execute(
        select(func.count(RoomReservation.id))
        .where(RoomReservation.start_time >= start)
        .where(RoomReservation.start_time < end)
        .where(RoomReservation.status == ReservationStatus.no_show)
    )
    no_show_count = no_show_result.scalar() or 0

    # Get by room breakdown
    by_room_result = await db.execute(
        select(Room.id, Room.name, func.count(RoomReservation.id))
        .join(Room, RoomReservation.room_id == Room.id)
        .where(RoomReservation.start_time >= start)
        .where(RoomReservation.start_time < end)
        .where(RoomReservation.status == ReservationStatus.no_show)
        .group_by(Room.id, Room.name)
    )
    by_room = [
        {"room_id": row[0], "room_name": row[1], "no_show_count": row[2]}
        for row in by_room_result.all()
    ]

    # Get by day of week
    dow_result = await db.execute(
        select(func.extract("dow", RoomReservation.start_time), func.count(RoomReservation.id))
        .where(RoomReservation.start_time >= start)
        .where(RoomReservation.start_time < end)
        .where(RoomReservation.status == ReservationStatus.no_show)
        .group_by(func.extract("dow", RoomReservation.start_time))
    )
    day_names = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]
    by_day = {day: 0 for day in day_names}
    for row in dow_result.all():
        by_day[day_names[int(row[0])]] = row[1]

    # Get repeat no-show patrons
    repeat_result = await db.execute(
        select(
            RoomReservation.patron_id,
            User.first_name,
            User.last_name,
            User.email,
            func.count(RoomReservation.id).label("no_show_count"),
        )
        .join(User, RoomReservation.patron_id == User.id)
        .where(RoomReservation.start_time >= start)
        .where(RoomReservation.start_time < end)
        .where(RoomReservation.status == ReservationStatus.no_show)
        .group_by(RoomReservation.patron_id, User.first_name, User.last_name, User.email)
        .having(func.count(RoomReservation.id) > 1)
        .order_by(func.count(RoomReservation.id).desc())
        .limit(20)
    )
    repeat_no_shows = [
        {
            "patron_id": row[0],
            "name": f"{row[1]} {row[2]}",
            "email": row[3],
            "no_show_count": row[4],
        }
        for row in repeat_result.all()
    ]

    return NoShowReport(
        period_start=start,
        period_end=end,
        total_reservations=total,
        no_show_count=no_show_count,
        no_show_rate=(no_show_count / total * 100) if total > 0 else 0,
        by_room=by_room,
        by_day_of_week=by_day,
        repeat_no_show_patrons=repeat_no_shows,
    )


@router.get("/equipment/{equipment_id:int}")
async def get_equipment__equipment_id_(
    equipment_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Get /equipment/{equipment_id:int} information."""
    from app.models.equipment import Equipment
    from app.schemas.equipment import EquipmentResponse

    stmt = select(Equipment).where(Equipment.id == equipment_id)
    result = await db.execute(stmt)
    equipment = result.scalars().first()

    if not equipment:
        raise HTTPException(status_code=404, detail="Equipment not found")

    return EquipmentResponse.model_validate(equipment)
