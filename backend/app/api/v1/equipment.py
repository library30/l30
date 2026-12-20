# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""
Equipment Lending API routes.

Handles equipment CRUD, checkout/return, agreements, maintenance, and reservations.
"""

import math
from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from ...core.database import get_db
from ...core.pagination_config import PaginationDefaults
from ...models.equipment import (
    EquipmentCondition,
    EquipmentStatus,
    EquipmentType,
)
from ...models.user import User
from ...schemas.equipment import (
    EquipmentAvailabilityResponse,
    EquipmentBriefResponse,
    EquipmentCreate,
    EquipmentListResponse,
    EquipmentResponse,
    EquipmentUpdate,
)
from ...services import equipment_service

from .auth import get_current_user, get_optional_user
from .dependencies import require_staff
from .equipment_checkout_routes import router as equipment_checkout_router
from .equipment_agreement_routes import router as equipment_agreement_router
from .equipment_reservation_routes import router as equipment_reservation_router
from .equipment_maintenance_routes import router as equipment_maintenance_router
from .equipment_report_routes import router as equipment_report_router
from .equipment_patron_routes import router as equipment_patron_router

router = APIRouter(prefix="/equipment", tags=["equipment"])


# ============================================================================
# Equipment CRUD Endpoints
# ============================================================================


@router.get("", response_model=EquipmentListResponse)
async def list_equipment(
    page: int = Query(1, ge=1),
    per_page: int = Query(
        PaginationDefaults.DEFAULT_PAGE_SIZE, ge=1, le=PaginationDefaults.MAX_PAGE_SIZE
    ),
    equipment_type: Optional[EquipmentType] = Query(None),
    status: Optional[EquipmentStatus] = Query(None),
    condition: Optional[EquipmentCondition] = Query(None),
    location: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    available_only: bool = Query(False),
    db: AsyncSession = Depends(get_db),
    current_user: Optional[User] = Depends(get_optional_user),
):
    """List equipment with optional filters. Available to all users (public endpoint)."""
    items, total = await equipment_service.list_equipment(
        db=db,
        page=page,
        per_page=per_page,
        equipment_type=equipment_type,
        status=status,
        condition=condition,
        location=location,
        search=search,
        available_only=available_only,
    )

    return EquipmentListResponse(
        items=[EquipmentResponse.model_validate(item) for item in items],
        total=total,
        page=page,
        per_page=per_page,
        pages=math.ceil(total / per_page) if total > 0 else 0,
    )


@router.get("/available", response_model=list[EquipmentBriefResponse])
async def list_available_equipment(
    equipment_type: Optional[EquipmentType] = Query(None),
    db: AsyncSession = Depends(get_db),
    current_user: Optional[User] = Depends(get_optional_user),
):
    """List available equipment for checkout. Quick public endpoint for patron view."""
    items, _ = await equipment_service.list_equipment(
        db=db,
        page=1,
        per_page=100,
        equipment_type=equipment_type,
        available_only=True,
    )

    return [EquipmentBriefResponse.model_validate(item) for item in items]


@router.get("/{equipment_id:int}", response_model=EquipmentResponse)
async def get_equipment(
    equipment_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get equipment details by ID."""
    equipment = await equipment_service.get_equipment(db, equipment_id)
    if not equipment:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Equipment not found")
    return EquipmentResponse.model_validate(equipment)


@router.get("/barcode/{barcode}", response_model=EquipmentResponse)
async def get_equipment_by_barcode(
    barcode: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get equipment by barcode (for scanning)."""
    equipment = await equipment_service.get_equipment_by_barcode(db, barcode)
    if not equipment:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Equipment not found")
    return EquipmentResponse.model_validate(equipment)


@router.post("", response_model=EquipmentResponse, status_code=status.HTTP_201_CREATED)
async def create_equipment(
    equipment_in: EquipmentCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Create new equipment item. Staff only."""
    equipment = await equipment_service.create_equipment(
        db=db,
        data=equipment_in.model_dump(),
        created_by_id=current_user.id,
    )
    return EquipmentResponse.model_validate(equipment)


@router.patch("/{equipment_id}", response_model=EquipmentResponse)
async def update_equipment(
    equipment_id: int,
    equipment_in: EquipmentUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Update equipment item. Staff only."""
    equipment = await equipment_service.update_equipment(
        db=db,
        equipment_id=equipment_id,
        data=equipment_in.model_dump(exclude_unset=True),
    )
    if not equipment:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Equipment not found")
    return EquipmentResponse.model_validate(equipment)


@router.post("/{equipment_id}/retire", response_model=EquipmentResponse)
async def retire_equipment(
    equipment_id: int,
    notes: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Retire equipment from circulation. Staff only."""
    equipment = await equipment_service.retire_equipment(
        db=db,
        equipment_id=equipment_id,
        notes=notes,
    )
    if not equipment:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Equipment not found")
    return EquipmentResponse.model_validate(equipment)


@router.get("/{equipment_id}/availability", response_model=EquipmentAvailabilityResponse)
async def check_equipment_availability(
    equipment_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Check equipment availability and reservation queue."""
    equipment = await equipment_service.get_equipment(db, equipment_id)
    if not equipment:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Equipment not found")

    reservations = await equipment_service.get_equipment_reservations(db, equipment_id)

    # Calculate next available date
    next_available = None
    if equipment.status != EquipmentStatus.AVAILABLE and reservations:
        # Simple estimate based on reservation end dates
        for res in reservations:
            if res.end_date > date.today():
                if not next_available or res.end_date < next_available:
                    next_available = res.end_date

    # Calculate queue position for current user
    queue_position = None
    for i, res in enumerate(reservations, 1):
        if res.user_id == current_user.id:
            queue_position = i
            break

    return EquipmentAvailabilityResponse(
        equipment_id=equipment_id,
        is_available=equipment.is_available,
        current_status=equipment.status,
        next_available_date=next_available,
        pending_reservations=len(reservations),
        queue_position=queue_position,
    )


# Included after the core routes above so the sub-route paths register in the
# same order as before the split (route resolution depends on that order).
router.include_router(equipment_checkout_router)
router.include_router(equipment_agreement_router)
router.include_router(equipment_reservation_router)
router.include_router(equipment_maintenance_router)
router.include_router(equipment_report_router)
router.include_router(equipment_patron_router)
