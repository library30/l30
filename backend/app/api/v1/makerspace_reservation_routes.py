# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Makerspace reservation routes."""

from app.core.logging import get_logger
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from ...core.database import get_db
from ...core.pagination_config import PaginationDefaults
from ...core.rate_limit import limiter
from ...models.makerspace import (
    MakerspaceReservationStatus,
)
from ...models.user import User
from ...schemas.common import PaginationInfo
from ...schemas.makerspace import (
    ReservationCreate,
    ReservationResponse,
    ReservationWithDetails,
    PaginatedReservationWithDetailsResponse,
)
from ...services.makerspace_service import (
    ReservationService,
)
from .auth import get_current_user
from .dependencies import is_staff_or_admin

logger = get_logger(__name__)

router = APIRouter()


# =============================================================================
# Reservation Endpoints
# =============================================================================


@router.get("/my/reservations", response_model=PaginatedReservationWithDetailsResponse)
@limiter.limit("60/minute")
async def get_my_reservations(
    request: Request,
    status: MakerspaceReservationStatus | None = Query(None),
    start_date: date | None = Query(None),
    end_date: date | None = Query(None),
    page: int = Query(1, ge=1),
    per_page: int = Query(
        PaginationDefaults.DEFAULT_PAGE_SIZE, ge=1, le=PaginationDefaults.MAX_PAGE_SIZE
    ),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get current user's reservations."""
    reservations, total = await ReservationService.get_reservations(
        db,
        user_id=current_user.id,
        status=status,
        start_date=start_date,
        end_date=end_date,
        page=page,
        per_page=per_page,
    )

    items = []
    for r in reservations:
        r_dict = ReservationResponse.model_validate(r).model_dump()
        r_dict["user_name"] = current_user.full_name
        r_dict["user_email"] = current_user.email
        r_dict["resource_name"] = r.resource.name if r.resource else None
        r_dict["resource_type"] = r.resource.resource_type if r.resource else None
        items.append(ReservationWithDetails(**r_dict))

    total_pages = (total + per_page - 1) // per_page if per_page > 0 else 0
    return PaginatedReservationWithDetailsResponse(
        data=items,
        pagination=PaginationInfo(
            page=page,
            per_page=per_page,
            total=total,
            total_pages=total_pages,
            has_next=page < total_pages,
            has_previous=page > 1,
        ),
    )


@router.post(
    "/reservations", response_model=ReservationResponse, status_code=status.HTTP_201_CREATED
)
@limiter.limit("10/minute")
async def create_reservation(
    request: Request,
    reservation_data: ReservationCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Create a new reservation."""
    try:
        reservation = await ReservationService.create(
            db,
            user_id=current_user.id,
            resource_id=reservation_data.resource_id,
            start_time=reservation_data.start_time,
            end_time=reservation_data.end_time,
            project_name=reservation_data.project_name,
            project_description=reservation_data.project_description,
            notes=reservation_data.notes,
        )

        logger.info(f"Reservation created: {reservation.id} by user {current_user.id}")

        # Send reservation confirmation notification
        try:
            from ...services.makerspace_notification_service import MakerspaceNotificationService

            reservation.user = current_user
            await MakerspaceNotificationService.notify_reservation_created(db, reservation)
        except Exception as e:  # noqa: BLE001  # best-effort notification — reservation already created
            logger.warning(f"Failed to send reservation notification: {e}")

        return ReservationResponse.model_validate(reservation)

    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)) from e


@router.get("/reservations/{reservation_id}", response_model=ReservationWithDetails)
@limiter.limit("120/minute")
async def get_reservation(
    request: Request,
    reservation_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get a specific reservation."""
    reservation = await ReservationService.get_by_id(db, reservation_id)
    if not reservation:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Reservation not found")

    # Only allow user to see their own reservations (or staff)
    if reservation.user_id != current_user.id and not is_staff_or_admin(current_user):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not authorized")

    r_dict = ReservationResponse.model_validate(reservation).model_dump()
    r_dict["user_name"] = reservation.user.full_name if reservation.user else None
    r_dict["user_email"] = reservation.user.email if reservation.user else None
    r_dict["resource_name"] = reservation.resource.name if reservation.resource else None
    r_dict["resource_type"] = reservation.resource.resource_type if reservation.resource else None

    return ReservationWithDetails(**r_dict)


@router.delete("/reservations/{reservation_id}", status_code=status.HTTP_204_NO_CONTENT)
@limiter.limit("10/minute")
async def cancel_reservation(
    request: Request,
    reservation_id: int,
    reason: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Cancel a reservation."""
    reservation = await ReservationService.get_by_id(db, reservation_id)
    if not reservation:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Reservation not found")

    if reservation.user_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not authorized")

    try:
        await ReservationService.cancel(db, reservation, current_user.id, reason)
        logger.info(f"Reservation {reservation_id} cancelled by user {current_user.id}")
        return None
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)) from e
