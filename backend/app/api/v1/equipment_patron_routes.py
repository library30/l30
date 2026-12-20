# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Patron-facing equipment catalog and loan routes."""

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ...core.database import get_db
from ...models.equipment import (
    EquipmentCheckout,
    EquipmentCondition,
    EquipmentType,
)
from ...models.user import User
from ...schemas.equipment import (
    EquipmentItemResponse,
    PatronCheckoutRequest,
    PatronCheckoutResponse,
    PatronEquipmentListResponse,
    PatronLoanListResponse,
    PatronLoanResponse,
)
from ...services import equipment_service

from .auth import get_optional_user
from .dependencies import require_patron

router = APIRouter()


# ============================================================================
# Patron-Facing Endpoints
# ============================================================================


@router.get("/catalog", response_model=PatronEquipmentListResponse)
async def list_equipment_catalog(
    equipment_type: Optional[EquipmentType] = Query(None),
    available_only: bool = Query(False),
    db: AsyncSession = Depends(get_db),
    current_user: Optional[User] = Depends(get_optional_user),
):
    """
    List available equipment for patrons.

    Public endpoint that returns equipment with optional filtering by type
    and availability. Returns a simplified patron-friendly response.
    """
    items, total = await equipment_service.list_equipment(
        db=db,
        page=1,
        per_page=100,
        equipment_type=equipment_type,
        available_only=available_only,
    )

    return PatronEquipmentListResponse(
        items=[EquipmentItemResponse.model_validate(item) for item in items],
        total=total,
    )


@router.post(
    "/checkouts",
    response_model=PatronCheckoutResponse,
    status_code=status.HTTP_201_CREATED,
)
async def patron_checkout_equipment(
    checkout_in: PatronCheckoutRequest,
    db: AsyncSession = Depends(get_db),
    patron: User = Depends(require_patron),
):
    """
    Patron checks out equipment for themselves.

    Requires patron authentication. Creates a checkout record and marks
    the equipment as checked out. The patron must have a signed agreement
    if the equipment requires one.
    """
    checkout = await equipment_service.checkout_equipment(
        db=db,
        equipment_id=checkout_in.equipment_id,
        patron_id=patron.id,
    )

    # Fetch equipment name for the response
    equipment = await equipment_service.get_equipment(db, checkout.equipment_id)

    return PatronCheckoutResponse(
        id=checkout.id,
        equipment_id=checkout.equipment_id,
        equipment_name=equipment.name if equipment else None,
        checked_out_at=checkout.checked_out_at,
        due_date=checkout.due_date,
        status=checkout.status,
    )


@router.get("/checkouts/mine", response_model=PatronLoanListResponse)
async def patron_get_my_loans(
    db: AsyncSession = Depends(get_db),
    patron: User = Depends(require_patron),
):
    """
    Patron views their own equipment loans.

    Returns all active and historical loans for the authenticated patron,
    including an overdue indicator for each loan.
    """
    from app.core.datetime_utils import utc_now

    checkouts, _ = await equipment_service.get_patron_equipment_checkouts(
        db=db,
        patron_id=patron.id,
        include_history=True,
    )

    items = []
    for checkout in checkouts:
        equipment = await equipment_service.get_equipment(db, checkout.equipment_id)

        is_overdue = (
            checkout.status in ("active", "overdue")
            and checkout.due_date is not None
            and utc_now() > checkout.due_date
        )

        items.append(
            PatronLoanResponse(
                id=checkout.id,
                equipment_id=checkout.equipment_id,
                equipment_name=equipment.name if equipment else None,
                checked_out_at=checkout.checked_out_at,
                due_date=checkout.due_date,
                returned_at=checkout.returned_at,
                status=checkout.status,
                is_overdue=is_overdue,
            )
        )

    return PatronLoanListResponse(items=items)


@router.post("/checkouts/{checkout_id}/return", response_model=PatronLoanResponse)
async def patron_return_equipment(
    checkout_id: int,
    db: AsyncSession = Depends(get_db),
    patron: User = Depends(require_patron),
):
    """
    Patron initiates return of checked-out equipment.

    Marks the checkout as returned. The patron can only return their own
    checkouts. Condition is set to the same condition as at checkout time
    (staff can update condition later via the staff return endpoint).
    """
    from app.core.datetime_utils import utc_now

    # Verify the checkout belongs to the patron
    result = await db.execute(
        select(EquipmentCheckout).where(
            EquipmentCheckout.id == checkout_id,
            EquipmentCheckout.user_id == patron.id,
        )
    )
    checkout = result.scalar_one_or_none()

    if not checkout:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Checkout not found",
        )

    if checkout.status not in ("active", "overdue"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This checkout is not currently active",
        )

    # Use the condition at checkout as the default return condition
    condition_at_return = checkout.condition_at_checkout or EquipmentCondition.GOOD

    returned = await equipment_service.return_equipment(
        db=db,
        checkout_id=checkout_id,
        condition_at_return=condition_at_return,
        staff_id=patron.id,
        notes="Self-service return by patron",
    )

    equipment = await equipment_service.get_equipment(db, returned.equipment_id)

    is_overdue = (
        returned.status in ("active", "overdue")
        and returned.due_date is not None
        and utc_now() > returned.due_date
    )

    return PatronLoanResponse(
        id=returned.id,
        equipment_id=returned.equipment_id,
        equipment_name=equipment.name if equipment else None,
        checked_out_at=returned.checked_out_at,
        due_date=returned.due_date,
        returned_at=returned.returned_at,
        status=returned.status,
        is_overdue=is_overdue,
    )
