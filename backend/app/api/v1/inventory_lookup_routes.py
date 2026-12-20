# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Inventory barcode lookup and per-copy condition/repair info routes."""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from ...core.database import get_db
from ...models.inventory import (
    ConditionChange,
    ItemCondition,
    ItemCopy,
)
from ...models.user import User
from ...schemas.inventory import (
    ItemCopyResponse,
)
from .auth import get_current_user
from .dependencies import require_staff
from .inventory_helpers import REPAIR_TRANSITIONS, VALID_CONDITION_TRANSITIONS

router = APIRouter()


# ============ Barcode Lookup ============


@router.get("/lookup/{barcode}", response_model=ItemCopyResponse)
async def lookup_barcode(
    barcode: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Look up an item by barcode"""
    await require_staff(current_user)

    result = await db.execute(
        select(ItemCopy)
        .where(ItemCopy.barcode == barcode)
        .options(selectinload(ItemCopy.catalog_item))
    )
    copy = result.scalar_one_or_none()
    if not copy:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Item not found")

    response = ItemCopyResponse.model_validate(copy)
    response.catalog_title = copy.catalog_item.title if copy.catalog_item else None
    response.catalog_author = copy.catalog_item.author if copy.catalog_item else None
    return response


@router.get("/copies/{copy_id}/condition")
async def get_copies_condition_info(
    copy_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Get information about logging condition changes for an item copy.

    Returns current condition, valid transitions, and endpoint metadata.
    """
    await require_staff(current_user)

    # Get the copy
    result = await db.execute(
        select(ItemCopy).where(ItemCopy.id == copy_id).options(selectinload(ItemCopy.catalog_item))
    )
    copy = result.scalar_one_or_none()

    if not copy:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Copy not found")

    # Get condition history count
    history_count_result = await db.execute(
        select(func.count(ConditionChange.id)).where(ConditionChange.item_copy_id == copy_id)
    )
    history_count = history_count_result.scalar() or 0

    # Determine valid transitions from current condition
    valid_transitions = list(VALID_CONDITION_TRANSITIONS.get(copy.condition, set()))

    return {
        "endpoint": f"POST /inventory/copies/{copy_id}/condition",
        "description": "Log a condition change for this item copy",
        "method": "POST",
        "item_copy": {
            "id": copy.id,
            "barcode": copy.barcode,
            "current_condition": str(copy.condition),
            "location": copy.location,
            "catalog_title": copy.catalog_item.title if copy.catalog_item else None,
        },
        "valid_transitions": [c.value for c in valid_transitions],
        "condition_history_count": history_count,
        "required_fields": ["new_condition"],
        "optional_fields": ["damage_type", "damage_description", "repair_notes", "repair_cost"],
        "notes": [
            "Repairs (condition improvements) must use POST /copies/{copy_id}/repair",
            "Withdrawn items cannot be changed to other conditions",
            "Condition changes create an audit trail",
        ],
        "all_conditions": [c.value for c in ItemCondition],
    }


@router.get("/copies/{copy_id}/repair")
async def get_copies_repair_info(
    copy_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Get information about repairing an item copy.

    Returns current condition, valid repair transitions, and repair endpoint metadata.
    """
    await require_staff(current_user)

    # Get the copy
    result = await db.execute(
        select(ItemCopy).where(ItemCopy.id == copy_id).options(selectinload(ItemCopy.catalog_item))
    )
    copy = result.scalar_one_or_none()

    if not copy:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Copy not found")

    # Determine valid repair transitions from current condition
    repair_options = list(REPAIR_TRANSITIONS.get(copy.condition, set()))
    can_repair = len(repair_options) > 0

    # Get recent condition changes
    recent_changes_result = await db.execute(
        select(ConditionChange)
        .where(ConditionChange.item_copy_id == copy_id)
        .order_by(ConditionChange.created_at.desc())
        .limit(5)
    )
    recent_changes = recent_changes_result.scalars().all()

    return {
        "endpoint": f"POST /inventory/copies/{copy_id}/repair",
        "description": "Repair an item copy, improving its condition",
        "method": "POST",
        "item_copy": {
            "id": copy.id,
            "barcode": copy.barcode,
            "current_condition": str(copy.condition),
            "location": copy.location,
            "catalog_title": copy.catalog_item.title if copy.catalog_item else None,
        },
        "can_repair": can_repair,
        "valid_repair_transitions": [c.value for c in repair_options],
        "required_fields": ["new_condition", "repair_notes"],
        "optional_fields": ["repair_cost"],
        "recent_condition_changes": [
            {
                "from": str(change.previous_condition),
                "to": str(change.new_condition),
                "date": change.created_at.isoformat(),
                "is_repair": change.repair_notes is not None,
            }
            for change in recent_changes
        ],
        "notes": [
            "Repairs can only improve condition (e.g., DAMAGED -> GOOD)",
            "This is the only way to improve item condition",
            "Regular condition changes use POST /copies/{copy_id}/condition",
        ],
    }
