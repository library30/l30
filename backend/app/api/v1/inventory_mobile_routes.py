# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Inventory mobile scanning routes: sections, section items, batch scan, withdraw info."""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from ...core.database import get_db
from ...models.inventory import (
    AuditScan,
    InventoryAudit,
    ItemCondition,
    ItemCopy,
)
from ...models.user import User
from ...schemas.inventory import (
    AuditScanCreate,
)
from .auth import get_current_user
from .dependencies import require_staff

router = APIRouter()


# ============ Mobile Scanning Endpoints ============


@router.get("/sections")
async def list_sections(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List all inventory sections (distinct locations) with item counts."""
    await require_staff(current_user)

    result = await db.execute(
        select(
            ItemCopy.location,
            func.count(ItemCopy.id).label("item_count"),
        )
        .where(
            ItemCopy.condition != ItemCondition.WITHDRAWN,
            ItemCopy.location.isnot(None),
            ItemCopy.location != "",
        )
        .group_by(ItemCopy.location)
        .order_by(ItemCopy.location)
    )
    rows = result.all()

    sections = []
    for row in rows:
        sections.append(
            {
                "location": row.location,
                "item_count": row.item_count,
            }
        )

    return {"sections": sections, "total_sections": len(sections)}


@router.get("/sections/{location}/items")
async def get_section_items(
    location: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Get all items in a section, ordered by call number for shelf-walking.
    Returns items in the order they should appear on shelves.
    """
    await require_staff(current_user)

    safe_location = location.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    result = await db.execute(
        select(ItemCopy)
        .where(
            ItemCopy.location.ilike(f"%{safe_location}%"),
            ItemCopy.condition != ItemCondition.WITHDRAWN,
        )
        .options(selectinload(ItemCopy.catalog_item))
        .order_by(ItemCopy.barcode)
    )
    copies = result.scalars().all()

    items = []
    for copy in copies:
        items.append(
            {
                "id": copy.id,
                "barcode": copy.barcode,
                "copy_number": copy.copy_number,
                "location": copy.location,
                "condition": str(copy.condition),
                "catalog_title": copy.catalog_item.title if copy.catalog_item else None,
                "catalog_author": copy.catalog_item.author if copy.catalog_item else None,
                "call_number": getattr(copy.catalog_item, "call_number", None)
                if copy.catalog_item
                else None,
            }
        )

    return {"items": items, "total": len(items), "location": location}


@router.post("/audits/{audit_id}/scan/batch", response_model=dict)
async def batch_scan_items(
    audit_id: int,
    scans: list[AuditScanCreate],
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Batch scan items for an audit - used by mobile scanner to sync offline scans.
    Returns results for each scan attempt.
    """
    await require_staff(current_user)

    # Verify audit
    audit_result = await db.execute(
        select(InventoryAudit).where(InventoryAudit.id == audit_id).with_for_update()
    )
    audit = audit_result.scalar_one_or_none()
    if not audit:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Audit not found")
    if audit.completed_at:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Audit is already completed"
        )

    results = []
    for scan_in in scans:
        # Find item by barcode
        copy_result = await db.execute(
            select(ItemCopy)
            .where(ItemCopy.barcode == scan_in.barcode)
            .options(selectinload(ItemCopy.catalog_item))
        )
        copy = copy_result.scalar_one_or_none()
        if not copy:
            results.append(
                {
                    "barcode": scan_in.barcode,
                    "status": "not_found",
                    "message": "Item not found",
                }
            )
            continue

        # Check if already scanned - use FOR UPDATE to prevent duplicate scans
        existing = await db.execute(
            select(AuditScan)
            .where(AuditScan.audit_id == audit_id, AuditScan.item_copy_id == copy.id)
            .with_for_update()
        )
        if existing.scalar_one_or_none():
            results.append(
                {
                    "barcode": scan_in.barcode,
                    "status": "already_scanned",
                    "title": copy.catalog_item.title if copy.catalog_item else None,
                    "message": "Already scanned",
                }
            )
            continue

        # Check if misplaced
        is_misplaced = False
        if scan_in.found_at_location and copy.location:
            is_misplaced = scan_in.found_at_location.lower() != copy.location.lower()

        scan = AuditScan(
            audit_id=audit_id,
            item_copy_id=copy.id,
            found_at_location=scan_in.found_at_location,
            is_misplaced=is_misplaced,
            scanned_by_id=current_user.id,
        )
        db.add(scan)

        audit.items_found += 1
        if is_misplaced:
            audit.items_misplaced += 1

        results.append(
            {
                "barcode": scan_in.barcode,
                "status": "found",
                "title": copy.catalog_item.title if copy.catalog_item else None,
                "is_misplaced": is_misplaced,
                "expected_location": copy.location,
                "message": "Scanned successfully",
            }
        )

    await db.commit()

    return {
        "audit_id": audit_id,
        "results": results,
        "total_processed": len(results),
        "total_found": sum(1 for r in results if r["status"] == "found"),
        "total_errors": sum(1 for r in results if r["status"] == "not_found"),
        "total_duplicates": sum(1 for r in results if r["status"] == "already_scanned"),
        "audit_progress": {
            "items_expected": audit.items_expected,
            "items_found": audit.items_found,
            "items_missing": audit.items_expected - audit.items_found,
            "items_misplaced": audit.items_misplaced,
            "completion_pct": round((audit.items_found / max(audit.items_expected, 1)) * 100, 1),
        },
    }


@router.get("/copies/{copy_id}/withdraw")
async def get_copies_withdraw_info(
    copy_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Get information about withdrawing an item copy from circulation.

    Returns item details and withdrawal endpoint metadata.
    """
    await require_staff(current_user)

    # Get the copy
    result = await db.execute(
        select(ItemCopy).where(ItemCopy.id == copy_id).options(selectinload(ItemCopy.catalog_item))
    )
    copy = result.scalar_one_or_none()

    if not copy:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Copy not found")

    # Check if already withdrawn
    is_withdrawn = copy.condition == ItemCondition.WITHDRAWN
    can_withdraw = not is_withdrawn

    # Get catalog item info
    catalog_info = None
    if copy.catalog_item:
        # Count other copies
        other_copies_result = await db.execute(
            select(func.count(ItemCopy.id)).where(
                ItemCopy.catalog_item_id == copy.catalog_item_id,
                ItemCopy.id != copy_id,
                ItemCopy.condition != ItemCondition.WITHDRAWN,
            )
        )
        other_copies = other_copies_result.scalar() or 0

        catalog_info = {
            "title": copy.catalog_item.title,
            "author": copy.catalog_item.author,
            "other_active_copies": other_copies,
        }

    return {
        "endpoint": f"POST /inventory/copies/{copy_id}/withdraw",
        "description": "Withdraw an item copy from circulation permanently",
        "method": "POST",
        "item_copy": {
            "id": copy.id,
            "barcode": copy.barcode,
            "current_condition": str(copy.condition),
            "location": copy.location,
            "replacement_cost": str(copy.replacement_cost) if copy.replacement_cost else None,
        },
        "catalog_item": catalog_info,
        "is_withdrawn": is_withdrawn,
        "can_withdraw": can_withdraw,
        "required_fields": ["reason"],
        "notes": [
            "Withdrawal is permanent - items cannot be un-withdrawn",
            "Use this for lost, severely damaged, or outdated items",
            "The item will be removed from circulation and marked for disposal",
        ],
        "common_reasons": [
            "Lost or missing",
            "Damaged beyond repair",
            "Outdated or superseded",
            "Poor condition",
            "Low circulation",
            "Part of weeding project",
        ],
    }
