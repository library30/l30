# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Inventory item copy routes: list/get/create/update, withdraw, repair, condition history and changes."""

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from ...core.database import get_db
from ...core.shortcuts import get_or_404
from ...models.catalog import CatalogItem
from ...models.inventory import (
    ConditionChange,
    ItemCondition,
    ItemCopy,
)
from ...models.lifecycle import LifecycleEventType
from ...models.user import User
from ...schemas.inventory import (
    ConditionChangeCreate,
    ConditionChangeResponse,
    ItemCopyCreate,
    ItemCopyListResponse,
    ItemCopyResponse,
    ItemCopyUpdate,
    RepairRequest,
    WithdrawRequest,
)
from .auth import get_current_user
from .dependencies import require_staff
from .lifecycle import create_lifecycle_event
from .inventory_helpers import REPAIR_TRANSITIONS, generate_barcode, validate_condition_transition

router = APIRouter()


# ============ Item Copies ============


@router.get("/copies", response_model=ItemCopyListResponse)
async def list_copies(
    catalog_item_id: int | None = Query(None),
    condition: ItemCondition | None = Query(None),
    location: str | None = Query(None),
    page: int = Query(1, ge=1),
    per_page: int = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List item copies with optional filters"""
    await require_staff(current_user)

    query = select(ItemCopy).options(selectinload(ItemCopy.catalog_item))
    count_query = select(func.count(ItemCopy.id))

    if catalog_item_id:
        query = query.where(ItemCopy.catalog_item_id == catalog_item_id)
        count_query = count_query.where(ItemCopy.catalog_item_id == catalog_item_id)

    if condition:
        query = query.where(ItemCopy.condition == condition)
        count_query = count_query.where(ItemCopy.condition == condition)

    if location:
        safe_location = location.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        query = query.where(ItemCopy.location.ilike(f"%{safe_location}%"))
        count_query = count_query.where(ItemCopy.location.ilike(f"%{safe_location}%"))

    total_result = await db.execute(count_query)
    total = total_result.scalar() or 0

    offset = (page - 1) * per_page
    query = query.offset(offset).limit(per_page).order_by(ItemCopy.created_at.desc())

    result = await db.execute(query)
    copies = result.scalars().all()

    items = []
    for copy in copies:
        item_dict = ItemCopyResponse.model_validate(copy).model_dump()
        item_dict["catalog_title"] = copy.catalog_item.title if copy.catalog_item else None
        item_dict["catalog_author"] = copy.catalog_item.author if copy.catalog_item else None
        items.append(item_dict)

    return ItemCopyListResponse(items=items, total=total, page=page, per_page=per_page)


@router.get("/copies/{copy_id}", response_model=ItemCopyResponse)
async def get_copy(
    copy_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get item copy details"""
    await require_staff(current_user)

    result = await db.execute(
        select(ItemCopy).where(ItemCopy.id == copy_id).options(selectinload(ItemCopy.catalog_item))
    )
    copy = result.scalar_one_or_none()
    if not copy:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Copy not found")

    response = ItemCopyResponse.model_validate(copy)
    response.catalog_title = copy.catalog_item.title if copy.catalog_item else None
    response.catalog_author = copy.catalog_item.author if copy.catalog_item else None
    return response


@router.post("/copies", response_model=ItemCopyResponse, status_code=status.HTTP_201_CREATED)
async def create_copy(
    copy_in: ItemCopyCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Create a new item copy"""
    await require_staff(current_user)

    # Verify catalog item exists
    cat_result = await db.execute(
        select(CatalogItem).where(CatalogItem.id == copy_in.catalog_item_id)
    )
    if not cat_result.scalar_one_or_none():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Catalog item not found")

    # Auto-generate barcode if not provided
    barcode = copy_in.barcode or generate_barcode()

    # Check barcode uniqueness
    existing = await db.execute(select(ItemCopy).where(ItemCopy.barcode == barcode))
    if existing.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Barcode already exists"
        )

    # Determine copy number - lock existing copies to prevent duplicate copy numbers
    # from concurrent creates. We lock the actual rows, not just query an aggregate.
    existing_copies_result = await db.execute(
        select(ItemCopy)
        .where(ItemCopy.catalog_item_id == copy_in.catalog_item_id)
        .with_for_update()
    )
    existing_copies = existing_copies_result.scalars().all()
    copy_number = len(existing_copies) + 1

    copy = ItemCopy(
        **copy_in.model_dump(exclude={"barcode", "copy_number"}),
        barcode=barcode,
        copy_number=copy_number,
    )
    db.add(copy)
    await db.flush()  # Flush to get the copy ID

    # Create lifecycle event
    await create_lifecycle_event(
        db=db,
        item_copy_id=copy.id,
        event_type=LifecycleEventType.COPY_CREATED,
        description=f"Item copy created with barcode {barcode}",
        performed_by_id=current_user.id,
    )

    await db.commit()
    await db.refresh(copy, attribute_names=["catalog_item"])
    response = ItemCopyResponse.model_validate(copy)
    response.catalog_title = copy.catalog_item.title if copy.catalog_item else None
    response.catalog_author = copy.catalog_item.author if copy.catalog_item else None
    return response


@router.patch("/copies/{copy_id}", response_model=ItemCopyResponse)
async def update_copy(
    copy_id: int,
    copy_in: ItemCopyUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Update an item copy"""
    await require_staff(current_user)

    copy = await get_or_404(db, ItemCopy, copy_id, "Copy not found")

    # Track if condition is being changed for audit trail
    update_data = copy_in.model_dump(exclude_unset=True)
    previous_condition = copy.condition
    new_condition = update_data.get("condition")
    condition_changed = new_condition is not None and new_condition != previous_condition

    # Validate condition transition if changing
    if condition_changed:
        validate_condition_transition(previous_condition, new_condition, allow_repair=False)

    # Apply updates
    for field, value in update_data.items():
        setattr(copy, field, value)

    # Create audit trail if condition changed
    if condition_changed:
        # Log the condition change
        change = ConditionChange(
            item_copy_id=copy_id,
            previous_condition=previous_condition,
            new_condition=new_condition,
            damage_description="Condition updated via item edit",
            reported_by_id=current_user.id,
        )
        db.add(change)

        # Create lifecycle event
        event_type = (
            LifecycleEventType.DAMAGED
            if new_condition == ItemCondition.DAMAGED
            else LifecycleEventType.CONDITION_CHANGED
        )
        await create_lifecycle_event(
            db=db,
            item_copy_id=copy_id,
            event_type=event_type,
            description=f"Condition changed from {str(previous_condition)} to {str(new_condition)}",
            metadata={
                "from": str(previous_condition),
                "to": str(new_condition),
                "source": "item_update",
            },
            performed_by_id=current_user.id,
        )

    await db.commit()
    await db.refresh(copy)
    return copy


@router.post("/copies/{copy_id}/withdraw", response_model=ItemCopyResponse)
async def withdraw_copy(
    copy_id: int,
    request: WithdrawRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Withdraw an item copy from circulation"""
    await require_staff(current_user)

    copy = await get_or_404(db, ItemCopy, copy_id, "Copy not found")

    # Capture previous condition before modifying
    previous_condition = copy.condition

    # Reject if already withdrawn
    if previous_condition == ItemCondition.WITHDRAWN:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Item is already withdrawn",
        )

    # Validate that item can be withdrawn
    validate_condition_transition(previous_condition, ItemCondition.WITHDRAWN, allow_repair=False)

    # Log the condition change
    change = ConditionChange(
        item_copy_id=copy_id,
        previous_condition=previous_condition,
        new_condition=ItemCondition.WITHDRAWN,
        damage_description=request.reason,
        reported_by_id=current_user.id,
    )
    db.add(change)

    copy.condition = ItemCondition.WITHDRAWN
    copy.notes = (copy.notes or "") + f"\nWithdrawn: {request.reason}"

    # Create lifecycle event
    await create_lifecycle_event(
        db=db,
        item_copy_id=copy_id,
        event_type=LifecycleEventType.CONDITION_CHANGED,
        description=f"Item withdrawn from circulation: {request.reason}",
        metadata={"reason": request.reason, "previous_condition": str(previous_condition)},
        performed_by_id=current_user.id,
    )

    await db.commit()
    await db.refresh(copy)
    return copy


@router.post("/copies/{copy_id}/repair", response_model=ItemCopyResponse)
async def repair_copy(
    copy_id: int,
    request: RepairRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Repair an item copy, improving its condition.
    This is the only way to transition an item to a better condition state.
    """
    await require_staff(current_user)

    copy = await get_or_404(db, ItemCopy, copy_id, "Copy not found")

    # Capture previous condition
    previous_condition = copy.condition

    # Validate this is a valid repair transition
    validate_condition_transition(previous_condition, request.new_condition, allow_repair=True)

    # Ensure this is actually a repair (improvement in condition)
    if request.new_condition not in REPAIR_TRANSITIONS.get(previous_condition, set()):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Repair endpoint is only for condition improvements. "
            f"Cannot repair from {str(previous_condition)} to {request.new_condition}",
        )

    # Log the condition change with repair details
    change = ConditionChange(
        item_copy_id=copy_id,
        previous_condition=previous_condition,
        new_condition=request.new_condition,
        repair_notes=request.repair_notes,
        repair_cost=request.repair_cost,
        repaired_at=datetime.now(timezone.utc),
        reported_by_id=current_user.id,
    )
    db.add(change)

    # Update the copy condition
    copy.condition = request.new_condition

    # Create lifecycle event
    await create_lifecycle_event(
        db=db,
        item_copy_id=copy_id,
        event_type=LifecycleEventType.REPAIRED,
        description=f"Item repaired from {str(previous_condition)} to {request.new_condition}",
        metadata={
            "from": str(previous_condition),
            "to": str(request.new_condition),
            "repair_notes": request.repair_notes,
            "repair_cost": str(request.repair_cost) if request.repair_cost else None,
        },
        performed_by_id=current_user.id,
    )

    await db.commit()
    await db.refresh(copy)
    return copy


# ============ Condition Changes ============


@router.get("/copies/{copy_id}/condition-history", response_model=list[ConditionChangeResponse])
async def get_condition_history(
    copy_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get condition change history for an item copy"""
    await require_staff(current_user)

    result = await db.execute(
        select(ConditionChange)
        .where(ConditionChange.item_copy_id == copy_id)
        .options(selectinload(ConditionChange.reported_by))
        .order_by(ConditionChange.created_at.desc())
    )
    changes = result.scalars().all()

    items = []
    for change in changes:
        item_dict = ConditionChangeResponse.model_validate(change).model_dump()
        item_dict["reported_by_name"] = change.reported_by.full_name if change.reported_by else None
        items.append(item_dict)
    return items


@router.post(
    "/copies/{copy_id}/condition",
    response_model=ConditionChangeResponse,
    status_code=status.HTTP_201_CREATED,
)
async def log_condition_change(
    copy_id: int,
    change_in: ConditionChangeCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Log a condition change for an item copy"""
    await require_staff(current_user)

    copy = await get_or_404(db, ItemCopy, copy_id, "Copy not found")

    # Capture previous condition before modifying
    previous_condition = copy.condition

    # Validate the condition transition
    validate_condition_transition(previous_condition, change_in.new_condition, allow_repair=False)

    change = ConditionChange(
        item_copy_id=copy_id,
        previous_condition=previous_condition,
        **change_in.model_dump(),
        reported_by_id=current_user.id,
    )
    db.add(change)

    # Update copy condition
    copy.condition = change_in.new_condition

    # Create lifecycle event
    event_type = (
        LifecycleEventType.DAMAGED
        if change_in.new_condition == ItemCondition.DAMAGED
        else LifecycleEventType.CONDITION_CHANGED
    )
    await create_lifecycle_event(
        db=db,
        item_copy_id=copy_id,
        event_type=event_type,
        description=f"Condition changed from {str(previous_condition)} to {str(change_in.new_condition)}",
        metadata={
            "from": str(previous_condition),
            "to": str(change_in.new_condition),
            "damage_type": (str(change_in.damage_type) if change_in.damage_type else None),
            "description": change_in.damage_description,
        },
        performed_by_id=current_user.id,
    )

    await db.commit()
    await db.refresh(change)
    return change
