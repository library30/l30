# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""
Inventory API routes.
Handles item copies, condition tracking, and inventory audits.
"""

from datetime import datetime, timezone

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ...core.database import get_db
from ...models.catalog import CatalogItem
from ...models.circulation import Checkout, CheckoutStatus
from ...models.inventory import (
    ItemCondition,
    ItemCopy,
)
from ...models.lifecycle import ItemLifecycleEvent
from ...models.shelf_reading import ShelfReadingSchedule
from ...models.user import User
from .dependencies import require_staff
from .inventory_copy_routes import router as copy_router
from .inventory_audit_routes import router as audit_router
from .inventory_lookup_routes import router as lookup_router
from .inventory_mobile_routes import router as mobile_router

router = APIRouter(prefix="/inventory", tags=["inventory"])


# ============ Dashboard ============


@router.get("/dashboard")
async def inventory_dashboard(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Inventory dashboard with summary stats."""
    total_copies = (await db.execute(select(func.count(ItemCopy.id)))).scalar() or 0
    good_condition = (
        await db.execute(
            select(func.count(ItemCopy.id)).where(ItemCopy.condition == ItemCondition.GOOD)
        )
    ).scalar() or 0
    withdrawn = (
        await db.execute(
            select(func.count(ItemCopy.id)).where(ItemCopy.condition == ItemCondition.WITHDRAWN)
        )
    ).scalar() or 0
    return {
        "total_copies": total_copies,
        "good_condition": good_condition,
        "withdrawn": withdrawn,
    }


@router.get("/collection-intelligence")
async def collection_intelligence_dashboard(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Aggregated collection intelligence dashboard.

    Returns condition breakdown, circulation stats, and recent lifecycle events
    for the collection dashboard overview.
    """
    # Condition breakdown (excluding withdrawn)
    condition_counts: dict[str, int] = {}
    for cond in [
        ItemCondition.NEW,
        ItemCondition.GOOD,
        ItemCondition.FAIR,
        ItemCondition.POOR,
        ItemCondition.DAMAGED,
    ]:
        count = (
            await db.execute(select(func.count(ItemCopy.id)).where(ItemCopy.condition == cond))
        ).scalar() or 0
        condition_counts[cond.value] = count

    total_active = sum(condition_counts.values())

    # Items currently checked out
    in_circulation = (
        await db.execute(
            select(func.count(Checkout.id)).where(Checkout.status == CheckoutStatus.active)
        )
    ).scalar() or 0

    circulation_pct = round((in_circulation / total_active * 100), 1) if total_active > 0 else 0

    # Poor + damaged count
    poor_damaged = condition_counts.get("poor", 0) + condition_counts.get("damaged", 0)

    # Shelf reading schedules overdue
    now = datetime.now(timezone.utc)
    overdue_reads = (
        await db.execute(
            select(func.count(ShelfReadingSchedule.id)).where(
                ShelfReadingSchedule.is_active == True,  # noqa: E712
                ShelfReadingSchedule.next_due_at <= now,
            )
        )
    ).scalar() or 0

    # Recent lifecycle events (last 5)
    recent_result = await db.execute(
        select(
            ItemLifecycleEvent.id,
            ItemLifecycleEvent.event_type,
            ItemLifecycleEvent.description,
            ItemLifecycleEvent.created_at,
            ItemLifecycleEvent.item_copy_id,
            ItemCopy.barcode,
            CatalogItem.title,
        )
        .join(ItemCopy, ItemLifecycleEvent.item_copy_id == ItemCopy.id)
        .join(CatalogItem, ItemCopy.catalog_item_id == CatalogItem.id)
        .order_by(ItemLifecycleEvent.created_at.desc())
        .limit(5)
    )
    recent_events = [
        {
            "id": row.id,
            "event_type": row.event_type,
            "description": row.description,
            "created_at": row.created_at.isoformat() if row.created_at else None,
            "item_copy_id": row.item_copy_id,
            "barcode": row.barcode,
            "title": row.title,
        }
        for row in recent_result.all()
    ]

    return {
        "total_items": total_active,
        "circulation_pct": circulation_pct,
        "in_circulation": in_circulation,
        "poor_damaged": poor_damaged,
        "condition_breakdown": condition_counts,
        "overdue_shelf_reads": overdue_reads,
        "recent_events": recent_events,
    }


# Keep extracted route groups at the end to preserve FastAPI match order.
router.include_router(copy_router)
router.include_router(audit_router)
router.include_router(lookup_router)
router.include_router(mobile_router)
