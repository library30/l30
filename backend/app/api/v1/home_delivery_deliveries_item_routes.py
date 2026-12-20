# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Home delivery routes: item selection for deliveries."""

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ...core.database import get_db
from ...models.home_delivery import (
    Delivery,
    DeliveryItem,
    DeliveryItemStatus,
)
from ...models.user import User
from ...schemas.home_delivery import (
    DeliveryItemAdd,
    DeliveryItemResponse,
    DeliveryItemUpdate,
)
from ...services.home_delivery_service import (
    DeliveryService,
)
from .dependencies import require_staff

router = APIRouter()


# ============================================================================
# Item Selection for Deliveries
# ============================================================================


@router.post(
    "/staff/deliveries/{delivery_id}/items",
    response_model=DeliveryItemResponse,
    status_code=status.HTTP_201_CREATED,
)
async def add_item_to_delivery(
    delivery_id: int,
    data: DeliveryItemAdd,
    staff_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """Add an item to a delivery."""
    try:
        item = await DeliveryService.add_item_to_delivery(
            db=db,
            delivery_id=delivery_id,
            item_id=data.item_id,
            item_copy_id=data.item_copy_id,
            selected_by_id=staff_user.id,
            selection_reason=data.selection_reason,
            patron_requested=data.patron_requested,
        )

        return DeliveryItemResponse.model_validate(item)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)) from e


@router.get("/staff/deliveries/{delivery_id}/items", response_model=list[DeliveryItemResponse])
async def get_delivery_items(
    delivery_id: int,
    staff_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """Get all items for a delivery."""
    result = await db.execute(
        select(DeliveryItem)
        .where(DeliveryItem.delivery_id == delivery_id)
        .order_by(DeliveryItem.id)
    )
    items = result.scalars().all()

    return [DeliveryItemResponse.model_validate(item) for item in items]


@router.patch(
    "/staff/deliveries/{delivery_id}/items/{item_id}", response_model=DeliveryItemResponse
)
async def update_delivery_item(
    delivery_id: int,
    item_id: int,
    data: DeliveryItemUpdate,
    staff_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """Update a delivery item status."""
    result = await db.execute(
        select(DeliveryItem).where(
            DeliveryItem.id == item_id, DeliveryItem.delivery_id == delivery_id
        )
    )
    item = result.scalar_one_or_none()

    if not item:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Delivery item not found")

    update_data = data.model_dump(exclude_unset=True)
    for key, value in update_data.items():
        setattr(item, key, value)

    if data.status == DeliveryItemStatus.returned:
        item.returned_at = datetime.now(timezone.utc)

    await db.commit()
    await db.refresh(item)

    return DeliveryItemResponse.model_validate(item)


@router.delete(
    "/staff/deliveries/{delivery_id}/items/{item_id}", status_code=status.HTTP_204_NO_CONTENT
)
async def remove_item_from_delivery(
    delivery_id: int,
    item_id: int,
    staff_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """Remove an item from a delivery."""
    result = await db.execute(
        select(DeliveryItem).where(
            DeliveryItem.id == item_id, DeliveryItem.delivery_id == delivery_id
        )
    )
    item = result.scalar_one_or_none()

    if not item:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Delivery item not found")

    if item.status not in [DeliveryItemStatus.pending, DeliveryItemStatus.selected]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Cannot remove item in current status"
        )

    # Update delivery count
    delivery_result = await db.execute(select(Delivery).where(Delivery.id == delivery_id))
    delivery = delivery_result.scalar_one()
    delivery.items_count = max(0, (delivery.items_count or 0) - 1)

    await db.delete(item)
    await db.commit()

    return None
