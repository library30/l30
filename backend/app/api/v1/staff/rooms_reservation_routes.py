# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Staff room reservation routes: pending, all, detail."""

from app.core.logging import get_logger
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ....core.database import get_db
from ....core.pagination import PaginationParams
from ....core.shortcuts import get_or_404
from ....core.rate_limit import limiter
from ....models.room import (
    ReservationStatus,
    Room,
    RoomReservation,
)
from ....models.user import User
from ....schemas.room import (
    ReservationDetailResponse,
    ReservationListResponse,
    ReservationResponse,
    RoomResponse,
)
from ..dependencies import require_staff

logger = get_logger(__name__)

router = APIRouter()


# ============================================================================
# Reservation Management
# ============================================================================


@router.get("/reservations/pending", response_model=ReservationListResponse)
@limiter.limit("60/minute")
async def list_pending_reservations(
    request: Request,
    room_id: int | None = Query(None),
    pagination: PaginationParams = Depends(),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """List all pending reservations awaiting approval."""
    query = select(RoomReservation).where(RoomReservation.status == ReservationStatus.pending)
    count_query = select(func.count(RoomReservation.id)).where(
        RoomReservation.status == ReservationStatus.pending
    )

    if room_id:
        query = query.where(RoomReservation.room_id == room_id)
        count_query = count_query.where(RoomReservation.room_id == room_id)

    total_result = await db.execute(count_query)
    total = total_result.scalar() or 0

    query = (
        query.offset(pagination.offset).limit(pagination.limit).order_by(RoomReservation.created_at)
    )

    result = await db.execute(query)
    reservations = result.scalars().all()

    # Get room and patron info
    room_ids = {r.room_id for r in reservations}
    patron_ids = {r.patron_id for r in reservations if r.patron_id}

    rooms_result = await db.execute(select(Room).where(Room.id.in_(room_ids)))
    rooms_map = {r.id: r for r in rooms_result.scalars().all()}

    patrons_map = {}
    if patron_ids:
        patrons_result = await db.execute(select(User).where(User.id.in_(patron_ids)))
        patrons_map = {p.id: p for p in patrons_result.scalars().all()}

    items = []
    for r in reservations:
        room = rooms_map.get(r.room_id)
        patron = patrons_map.get(r.patron_id) if r.patron_id else None
        items.append(
            ReservationResponse(
                **{k: v for k, v in r.__dict__.items() if not k.startswith("_")},
                room_name=room.name if room else None,
                patron_name=f"{patron.first_name} {patron.last_name}" if patron else r.contact_name,
            )
        )

    return {
        "items": items,
        "total": total,
        "page": pagination.page,
        "per_page": pagination.page_size,
    }


@router.get("/reservations/all", response_model=ReservationListResponse)
@limiter.limit("60/minute")
async def list_all_reservations(
    request: Request,
    room_id: int | None = Query(None),
    status_filter: str | None = Query(None),
    patron_id: int | None = Query(None),
    start_date: str | None = Query(None, description="YYYY-MM-DD"),
    end_date: str | None = Query(None, description="YYYY-MM-DD"),
    pagination: PaginationParams = Depends(),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """List all reservations with filtering options."""
    query = select(RoomReservation)
    count_query = select(func.count(RoomReservation.id))

    if room_id:
        query = query.where(RoomReservation.room_id == room_id)
        count_query = count_query.where(RoomReservation.room_id == room_id)

    if status_filter:
        try:
            status_enum = ReservationStatus(status_filter)
            query = query.where(RoomReservation.status == status_enum)
            count_query = count_query.where(RoomReservation.status == status_enum)
        except ValueError:
            logger.warning("Invalid reservation status filter ignored: %s", status_filter)

    if patron_id:
        query = query.where(RoomReservation.patron_id == patron_id)
        count_query = count_query.where(RoomReservation.patron_id == patron_id)

    if start_date:
        try:
            start = datetime.strptime(start_date, "%Y-%m-%d").replace(tzinfo=timezone.utc)
            query = query.where(RoomReservation.start_time >= start)
            count_query = count_query.where(RoomReservation.start_time >= start)
        except ValueError:
            logger.warning("Invalid start_date filter ignored: %s", start_date)

    if end_date:
        try:
            end = datetime.strptime(end_date, "%Y-%m-%d").replace(tzinfo=timezone.utc) + timedelta(
                days=1
            )
            query = query.where(RoomReservation.start_time < end)
            count_query = count_query.where(RoomReservation.start_time < end)
        except ValueError:
            logger.warning("Invalid end_date filter ignored: %s", end_date)

    total_result = await db.execute(count_query)
    total = total_result.scalar() or 0

    query = (
        query.offset(pagination.offset)
        .limit(pagination.limit)
        .order_by(RoomReservation.start_time.desc())
    )

    result = await db.execute(query)
    reservations = result.scalars().all()

    # Get room and patron info
    room_ids = {r.room_id for r in reservations}
    patron_ids = {r.patron_id for r in reservations if r.patron_id}

    rooms_result = await db.execute(select(Room).where(Room.id.in_(room_ids)))
    rooms_map = {r.id: r for r in rooms_result.scalars().all()}

    patrons_map = {}
    if patron_ids:
        patrons_result = await db.execute(select(User).where(User.id.in_(patron_ids)))
        patrons_map = {p.id: p for p in patrons_result.scalars().all()}

    items = []
    for r in reservations:
        room = rooms_map.get(r.room_id)
        patron = patrons_map.get(r.patron_id) if r.patron_id else None
        items.append(
            ReservationResponse(
                **{k: v for k, v in r.__dict__.items() if not k.startswith("_")},
                room_name=room.name if room else None,
                patron_name=f"{patron.first_name} {patron.last_name}" if patron else r.contact_name,
            )
        )

    return {
        "items": items,
        "total": total,
        "page": pagination.page,
        "per_page": pagination.page_size,
    }


@router.get("/reservations/{reservation_id:int}", response_model=ReservationDetailResponse)
@limiter.limit("60/minute")
async def get_reservation_details(
    request: Request,
    reservation_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Get detailed information about a reservation (staff view with internal notes)."""
    reservation = await get_or_404(db, RoomReservation, reservation_id, "Reservation not found")

    # Get room
    room_result = await db.execute(select(Room).where(Room.id == reservation.room_id))
    room = room_result.scalar_one_or_none()

    # Get patron
    patron = None
    if reservation.patron_id:
        patron_result = await db.execute(select(User).where(User.id == reservation.patron_id))
        patron = patron_result.scalar_one_or_none()

    # Get approver
    approver = None
    if reservation.approved_by:
        approver_result = await db.execute(select(User).where(User.id == reservation.approved_by))
        approver = approver_result.scalar_one_or_none()

    # Get child reservations if this is a recurring parent
    child_reservations = None
    if reservation.is_recurring:
        children_result = await db.execute(
            select(RoomReservation)
            .where(RoomReservation.parent_reservation_id == reservation.id)
            .order_by(RoomReservation.start_time)
        )
        children = children_result.scalars().all()
        child_reservations = [
            {"id": c.id, "start_time": c.start_time, "end_time": c.end_time, "status": c.status}
            for c in children
        ]

    return ReservationDetailResponse(
        **{k: v for k, v in reservation.__dict__.items() if not k.startswith("_")},
        room_name=room.name if room else None,
        patron_name=f"{patron.first_name} {patron.last_name}"
        if patron
        else reservation.contact_name,
        approver_name=f"{approver.first_name} {approver.last_name}" if approver else None,
        room=RoomResponse.model_validate(room) if room else None,
        child_reservations=child_reservations,
    )
