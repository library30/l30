# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Staff room equipment routes."""

from app.core.logging import get_logger

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ....core.database import get_db
from ....core.shortcuts import get_or_404
from ....core.rate_limit import limiter
from ....models.room import (
    RoomEquipment,
)
from ....models.user import User
from ....schemas.room import (
    EquipmentCreate,
    EquipmentResponse,
    EquipmentUpdate,
)
from ..dependencies import require_staff

logger = get_logger(__name__)

router = APIRouter()


# ============================================================================
# Equipment Management
# ============================================================================


@router.get("/equipment", response_model=list[EquipmentResponse])
@limiter.limit("60/minute")
async def list_all_equipment(
    request: Request,
    include_inactive: bool = Query(False),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """List all equipment items."""
    query = select(RoomEquipment)
    if not include_inactive:
        query = query.where(RoomEquipment.is_active == True)
    query = query.order_by(RoomEquipment.name)

    result = await db.execute(query)
    equipment = result.scalars().all()

    return [EquipmentResponse.model_validate(e) for e in equipment]


@router.post("/equipment", response_model=EquipmentResponse, status_code=status.HTTP_201_CREATED)
@limiter.limit("10/minute")
async def create_equipment(
    request: Request,
    equipment_in: EquipmentCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Create a new equipment item."""
    # Check for duplicate code
    existing = await db.execute(
        select(RoomEquipment).where(RoomEquipment.equipment_code == equipment_in.equipment_code)
    )
    if existing.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Equipment code already exists"
        )

    equipment = RoomEquipment(**equipment_in.model_dump())
    db.add(equipment)
    await db.commit()
    await db.refresh(equipment)

    logger.info(
        "Equipment created", extra={"equipment_id": equipment.id, "staff_id": current_user.id}
    )

    return EquipmentResponse.model_validate(equipment)


@router.put("/equipment/{equipment_id:int}", response_model=EquipmentResponse)
@limiter.limit("10/minute")
async def update_equipment(
    request: Request,
    equipment_id: int,
    equipment_in: EquipmentUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Update an equipment item."""
    equipment = await get_or_404(db, RoomEquipment, equipment_id, "Equipment not found")

    update_data = equipment_in.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(equipment, field, value)

    await db.commit()
    await db.refresh(equipment)

    return EquipmentResponse.model_validate(equipment)
