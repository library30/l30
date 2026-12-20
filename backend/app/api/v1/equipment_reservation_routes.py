# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Equipment reservation routes."""

import math
from typing import Optional

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from ...core.database import get_db
from ...core.pagination_config import PaginationDefaults
from ...models.user import User
from ...schemas.equipment import (
    ReservationCreate,
    ReservationListResponse,
    ReservationResponse,
)
from ...services import equipment_service

from .auth import get_current_user
from .dependencies import is_staff_or_admin, require_staff

router = APIRouter()


# ============================================================================
# Equipment Reservation Endpoints
# ============================================================================


@router.post(
    "/reservations", response_model=ReservationResponse, status_code=status.HTTP_201_CREATED
)
async def create_reservation(
    reservation_in: ReservationCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Create equipment reservation."""
    reservation = await equipment_service.create_reservation(
        db=db,
        equipment_id=reservation_in.equipment_id,
        patron_id=current_user.id,
        start_date=reservation_in.start_date,
        end_date=reservation_in.end_date,
        purpose=reservation_in.purpose,
        notes=reservation_in.notes,
    )

    equipment = await equipment_service.get_equipment(db, reservation.equipment_id)

    return ReservationResponse(
        id=reservation.id,
        equipment_id=reservation.equipment_id,
        user_id=reservation.user_id,
        status=reservation.status,
        start_date=reservation.start_date,
        end_date=reservation.end_date,
        position=reservation.position,
        notified_at=reservation.notified_at,
        pickup_deadline=reservation.pickup_deadline,
        purpose=reservation.purpose,
        notes=reservation.notes,
        confirmed_at=reservation.confirmed_at,
        cancelled_at=reservation.cancelled_at,
        cancellation_reason=reservation.cancellation_reason,
        created_at=reservation.created_at,
        updated_at=reservation.updated_at,
        equipment_name=equipment.name if equipment else None,
        equipment_type=equipment.equipment_type if equipment else None,
        equipment_barcode=equipment.barcode if equipment else None,
    )


@router.delete("/reservations/{reservation_id}", status_code=status.HTTP_204_NO_CONTENT)
async def cancel_reservation(
    reservation_id: int,
    reason: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Cancel equipment reservation."""
    reservation = await equipment_service.cancel_reservation(
        db=db,
        reservation_id=reservation_id,
        user_id=current_user.id,
        is_staff=is_staff_or_admin(current_user),
        reason=reason,
    )

    equipment = await equipment_service.get_equipment(db, reservation.equipment_id)

    return ReservationResponse(
        id=reservation.id,
        equipment_id=reservation.equipment_id,
        user_id=reservation.user_id,
        status=reservation.status,
        start_date=reservation.start_date,
        end_date=reservation.end_date,
        position=reservation.position,
        notified_at=reservation.notified_at,
        pickup_deadline=reservation.pickup_deadline,
        purpose=reservation.purpose,
        notes=reservation.notes,
        confirmed_at=reservation.confirmed_at,
        cancelled_at=reservation.cancelled_at,
        cancellation_reason=reservation.cancellation_reason,
        created_at=reservation.created_at,
        updated_at=reservation.updated_at,
        equipment_name=equipment.name if equipment else None,
        equipment_type=equipment.equipment_type if equipment else None,
        equipment_barcode=equipment.barcode if equipment else None,
    )


@router.get("/reservations/my", response_model=ReservationListResponse)
async def get_my_reservations(
    page: int = Query(1, ge=1),
    per_page: int = Query(
        PaginationDefaults.DEFAULT_PAGE_SIZE, ge=1, le=PaginationDefaults.MAX_PAGE_SIZE
    ),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get current user's equipment reservations."""
    reservations, total = await equipment_service.get_patron_reservations(
        db=db,
        patron_id=current_user.id,
        page=page,
        per_page=per_page,
    )

    items = []
    for res in reservations:
        equipment = await equipment_service.get_equipment(db, res.equipment_id)
        items.append(
            ReservationResponse(
                id=res.id,
                equipment_id=res.equipment_id,
                user_id=res.user_id,
                status=res.status,
                start_date=res.start_date,
                end_date=res.end_date,
                position=res.position,
                notified_at=res.notified_at,
                pickup_deadline=res.pickup_deadline,
                purpose=res.purpose,
                notes=res.notes,
                confirmed_at=res.confirmed_at,
                cancelled_at=res.cancelled_at,
                cancellation_reason=res.cancellation_reason,
                created_at=res.created_at,
                updated_at=res.updated_at,
                equipment_name=equipment.name if equipment else None,
                equipment_type=equipment.equipment_type if equipment else None,
                equipment_barcode=equipment.barcode if equipment else None,
            )
        )

    return ReservationListResponse(
        items=items,
        total=total,
        page=page,
        per_page=per_page,
        pages=math.ceil(total / per_page) if total > 0 else 0,
    )


@router.get("/{equipment_id}/reservations", response_model=list[ReservationResponse])
async def get_equipment_reservations(
    equipment_id: int,
    include_past: bool = Query(False),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Get reservations for equipment. Staff only."""
    reservations = await equipment_service.get_equipment_reservations(
        db=db,
        equipment_id=equipment_id,
        include_past=include_past,
    )

    equipment = await equipment_service.get_equipment(db, equipment_id)
    items = []

    for res in reservations:
        patron = await db.get(User, res.user_id)
        items.append(
            ReservationResponse(
                id=res.id,
                equipment_id=res.equipment_id,
                user_id=res.user_id,
                status=res.status,
                start_date=res.start_date,
                end_date=res.end_date,
                position=res.position,
                notified_at=res.notified_at,
                pickup_deadline=res.pickup_deadline,
                purpose=res.purpose,
                notes=res.notes,
                confirmed_at=res.confirmed_at,
                cancelled_at=res.cancelled_at,
                cancellation_reason=res.cancellation_reason,
                created_at=res.created_at,
                updated_at=res.updated_at,
                equipment_name=equipment.name if equipment else None,
                equipment_type=equipment.equipment_type if equipment else None,
                equipment_barcode=equipment.barcode if equipment else None,
                patron_name=patron.full_name if patron else None,
                patron_email=patron.email if patron else None,
            )
        )

    return items
