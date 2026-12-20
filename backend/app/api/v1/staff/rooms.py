# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Staff room management routes."""

from app.core.logging import get_logger
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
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
    RoomType,
)
from ....models.user import User
from ....schemas.room import (
    RoomCreate,
    RoomListResponse,
    RoomResponse,
    RoomUpdate,
)
from ..dependencies import require_staff

logger = get_logger(__name__)
from .rooms_reservation_routes import router as reservation_router
from .rooms_reservation_action_routes import router as reservation_action_router
from .rooms_equipment_routes import router as equipment_router
from .rooms_report_routes import router as report_router
from .rooms_accommodation_routes import router as accommodation_router

router = APIRouter(prefix="/staff/rooms", tags=["staff-rooms"])


# ============================================================================
# Room Management
# ============================================================================


@router.get("", response_model=RoomListResponse)
@limiter.limit("60/minute")
async def list_all_rooms(
    request: Request,
    include_inactive: bool = Query(False, description="Include inactive rooms"),
    room_type: str | None = Query(None),
    branch_id: int | None = Query(None),
    pagination: PaginationParams = Depends(),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """List all rooms for staff management."""
    query = select(Room)
    count_query = select(func.count(Room.id))

    if not include_inactive:
        query = query.where(Room.is_active == True)
        count_query = count_query.where(Room.is_active == True)

    if room_type:
        try:
            rt = RoomType(room_type)
            query = query.where(Room.room_type == rt)
            count_query = count_query.where(Room.room_type == rt)
        except ValueError:
            logger.warning("Invalid room_type filter ignored: %s", room_type)

    if branch_id:
        query = query.where(Room.branch_id == branch_id)
        count_query = count_query.where(Room.branch_id == branch_id)

    total_result = await db.execute(count_query)
    total = total_result.scalar() or 0

    query = query.offset(pagination.offset).limit(pagination.limit).order_by(Room.name)

    result = await db.execute(query)
    rooms = result.scalars().all()

    return {
        "items": [RoomResponse.model_validate(r) for r in rooms],
        "total": total,
        "page": pagination.page,
        "per_page": pagination.page_size,
    }


@router.post("", response_model=RoomResponse, status_code=status.HTTP_201_CREATED)
@limiter.limit("10/minute")
async def create_room(
    request: Request,
    room_in: RoomCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Create a new room."""
    # Check for duplicate name
    existing = await db.execute(select(Room).where(Room.name == room_in.name))
    if existing.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="A room with this name already exists"
        )

    room_data = room_in.model_dump()

    # Convert room_type string to enum
    room_data["room_type"] = RoomType(room_data["room_type"])

    # Handle operating_hours - convert from Pydantic model to dict
    if room_data.get("operating_hours"):
        if hasattr(room_data["operating_hours"], "model_dump"):
            room_data["operating_hours"] = room_data["operating_hours"].model_dump(
                exclude_none=True
            )

    # Handle available_equipment - convert from Pydantic models to dicts
    if room_data.get("available_equipment"):
        room_data["available_equipment"] = [
            e.model_dump() if hasattr(e, "model_dump") else e
            for e in room_data["available_equipment"]
        ]

    # Set requires_approval based on room type if not explicitly set
    if room_data["room_type"] in [RoomType.meeting_room, RoomType.event_space]:
        room_data["requires_approval"] = True

    room = Room(**room_data)
    db.add(room)
    await db.commit()
    await db.refresh(room)

    logger.info(
        "Room created by staff",
        extra={"room_id": room.id, "room_name": room.name, "staff_id": current_user.id},
    )

    return RoomResponse.model_validate(room)


@router.get("/{room_id:int}", response_model=RoomResponse)
@limiter.limit("60/minute")
async def get_room_details(
    request: Request,
    room_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Get detailed information about a room."""
    room = await get_or_404(db, Room, room_id, "Room not found")

    return RoomResponse.model_validate(room)


@router.put("/{room_id:int}", response_model=RoomResponse)
@limiter.limit("10/minute")
async def update_room(
    request: Request,
    room_id: int,
    room_in: RoomUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Update a room."""
    room = await get_or_404(db, Room, room_id, "Room not found")

    update_data = room_in.model_dump(exclude_unset=True)

    # Convert room_type string to enum if provided
    if "room_type" in update_data and update_data["room_type"]:
        update_data["room_type"] = RoomType(update_data["room_type"])

    # Handle operating_hours
    if "operating_hours" in update_data and update_data["operating_hours"]:
        if hasattr(update_data["operating_hours"], "model_dump"):
            update_data["operating_hours"] = update_data["operating_hours"].model_dump(
                exclude_none=True
            )

    # Handle available_equipment
    if "available_equipment" in update_data and update_data["available_equipment"]:
        update_data["available_equipment"] = [
            e.model_dump() if hasattr(e, "model_dump") else e
            for e in update_data["available_equipment"]
        ]

    for field, value in update_data.items():
        setattr(room, field, value)

    await db.commit()
    await db.refresh(room)

    logger.info("Room updated by staff", extra={"room_id": room_id, "staff_id": current_user.id})

    return RoomResponse.model_validate(room)


@router.delete("/{room_id:int}", status_code=status.HTTP_204_NO_CONTENT)
@limiter.limit("10/minute")
async def deactivate_room(
    request: Request,
    room_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Deactivate a room (soft delete)."""
    room = await get_or_404(db, Room, room_id, "Room not found")

    # Check for active reservations
    active_count = await db.execute(
        select(func.count(RoomReservation.id))
        .where(RoomReservation.room_id == room_id)
        .where(
            RoomReservation.status.in_(
                [
                    ReservationStatus.pending,
                    ReservationStatus.confirmed,
                ]
            )
        )
        .where(RoomReservation.start_time >= datetime.now(timezone.utc))
    )
    count = active_count.scalar() or 0

    if count > 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cannot deactivate room with {count} active/upcoming reservations. Cancel them first.",
        )

    room.is_active = False
    await db.commit()

    logger.info(
        "Room deactivated by staff", extra={"room_id": room_id, "staff_id": current_user.id}
    )

    return None


@router.post("/{room_id:int}/activate")
@limiter.limit("10/minute")
async def activate_room(
    request: Request,
    room_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Reactivate a deactivated room."""
    room = await get_or_404(db, Room, room_id, "Room not found")

    room.is_active = True
    await db.commit()

    logger.info("Room activated by staff", extra={"room_id": room_id, "staff_id": current_user.id})

    return {"message": "Room activated successfully"}


# Keep extracted route groups at the end to preserve FastAPI match order.
router.include_router(reservation_router)
router.include_router(reservation_action_router)
router.include_router(equipment_router)
router.include_router(report_router)
router.include_router(accommodation_router)
