# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""RFID inventory mode, shelf reading, and missing item detection."""

from datetime import timedelta
from typing import Optional
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from ..core.error_codes import ErrorCode
from ..core.exceptions import (
    ResourceNotFoundError,
    ValidationError,
)
from ..models.catalog import CatalogItem
from ..models.circulation import Checkout, CheckoutStatus
from ..models.inventory import ItemCopy, InventoryAudit, AuditScan, ItemCondition
from ..models.rfid import (
    RFIDTag,
    RFIDSession,
    RFIDSessionType,
)
from ..models.user import User
from app.core.datetime_utils import utc_now
from app.services.rfid_core_service import create_session, record_scan, resolve_tag_to_item


# ============ Inventory Mode ============


async def start_inventory_session(
    db: AsyncSession,
    reader_id: int,
    operator: User,
    inventory_audit_id: Optional[int] = None,
    target_location: Optional[str] = None,
    create_audit: bool = False,
    audit_name: Optional[str] = None,
) -> RFIDSession:
    # Create audit if requested and no ID provided
    if create_audit and not inventory_audit_id:
        audit = InventoryAudit(
            name=audit_name or f"RFID Inventory Scan - {utc_now().strftime('%Y-%m-%d %H:%M')}",
            location_filter=target_location,
            created_by_id=operator.id,
        )

        # Count expected items
        count_query = select(func.count(ItemCopy.id)).where(
            ItemCopy.condition != ItemCondition.WITHDRAWN
        )
        if target_location:
            safe_loc = target_location.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            count_query = count_query.where(ItemCopy.location.ilike(f"%{safe_loc}%"))
        count_result = await db.execute(count_query)
        audit.items_expected = count_result.scalar() or 0

        db.add(audit)
        await db.flush()
        inventory_audit_id = audit.id

    session = await create_session(
        db=db,
        session_type=RFIDSessionType.INVENTORY_SCAN,
        reader_id=reader_id,
        operator=operator,
        inventory_audit_id=inventory_audit_id,
        target_location=target_location,
    )

    return session


async def process_inventory_scan(
    db: AsyncSession,
    session_id: int,
    tag_id: str,
    found_at_location: Optional[str] = None,
    signal_strength: Optional[float] = None,
) -> dict:
    # Get session
    session_result = await db.execute(
        select(RFIDSession).where(RFIDSession.id == session_id).with_for_update()
    )
    session = session_result.scalar_one_or_none()
    if not session:
        raise ResourceNotFoundError(code=ErrorCode.RESOURCE_NOT_FOUND, message="Session not found")

    if session.session_type != RFIDSessionType.INVENTORY_SCAN:
        raise ValidationError(
            code=ErrorCode.INVALID_PARAMETER, message="Session is not an inventory session"
        )

    # Record scan
    scan = await record_scan(
        db=db,
        session_id=session_id,
        tag_id=tag_id,
        signal_strength=signal_strength,
        found_at_location=found_at_location or session.target_location,
    )

    # If linked to audit, record audit scan too
    if session.inventory_audit_id and scan.rfid_tag_id:
        tag_data = await resolve_tag_to_item(db, tag_id)
        if tag_data:
            tag, copy, _ = tag_data

            # Check if already scanned in this audit
            existing_result = await db.execute(
                select(AuditScan).where(
                    AuditScan.audit_id == session.inventory_audit_id,
                    AuditScan.item_copy_id == copy.id,
                )
            )

            if not existing_result.scalar_one_or_none():
                # Create audit scan record
                is_misplaced = False
                if found_at_location and copy.location:
                    is_misplaced = found_at_location.lower() != copy.location.lower()

                audit_scan = AuditScan(
                    audit_id=session.inventory_audit_id,
                    item_copy_id=copy.id,
                    found_at_location=found_at_location,
                    is_misplaced=is_misplaced,
                    scanned_by_id=session.operator_id,
                )
                db.add(audit_scan)

                # Update audit stats
                audit_result = await db.execute(
                    select(InventoryAudit)
                    .where(InventoryAudit.id == session.inventory_audit_id)
                    .with_for_update()
                )
                audit = audit_result.scalar_one_or_none()
                if audit:
                    audit.items_found += 1
                    if is_misplaced:
                        audit.items_misplaced += 1

    scan.processed = True
    scan.process_result = "inventory_recorded"
    scan.processed_at = utc_now()
    session.tags_processed += 1

    return {
        "scan_id": scan.id,
        "tag_id": tag_id,
        "item_barcode": scan.item_barcode,
        "item_title": scan.item_title,
        "expected_location": scan.expected_location,
        "found_at_location": scan.found_at_location,
        "is_misplaced": scan.is_misplaced,
        "registered": scan.rfid_tag_id is not None,
    }


# ============ Shelf Reading ============


async def start_shelf_read_session(
    db: AsyncSession,
    reader_id: int,
    operator: User,
    target_location: str,
) -> RFIDSession:
    session = await create_session(
        db=db,
        session_type=RFIDSessionType.SHELF_READ,
        reader_id=reader_id,
        operator=operator,
        target_location=target_location,
    )
    return session


async def get_shelf_read_results(
    db: AsyncSession,
    session_id: int,
) -> dict:
    session_result = await db.execute(
        select(RFIDSession)
        .where(RFIDSession.id == session_id)
        .options(selectinload(RFIDSession.scans))
    )
    session = session_result.scalar_one_or_none()
    if not session:
        raise ResourceNotFoundError(code=ErrorCode.RESOURCE_NOT_FOUND, message="Session not found")

    misplaced_items = []
    unknown_tags = []
    items_in_correct_location = 0

    for scan in session.scans:
        if scan.rfid_tag_id is None:
            unknown_tags.append(scan.tag_id)
        elif scan.is_misplaced:
            misplaced_items.append(
                {
                    "tag_id": scan.tag_id,
                    "barcode": scan.item_barcode,
                    "title": scan.item_title,
                    "expected_location": scan.expected_location,
                    "found_at_location": scan.found_at_location,
                }
            )
        else:
            items_in_correct_location += 1

    return {
        "session_id": session_id,
        "location": session.target_location,
        "items_scanned": session.tags_scanned,
        "items_in_correct_location": items_in_correct_location,
        "items_misplaced": len(misplaced_items),
        "items_not_in_catalog": len(unknown_tags),
        "misplaced_items": misplaced_items,
        "unknown_tags": unknown_tags,
    }


# ============ Missing Item Detection ============


async def find_missing_items(
    db: AsyncSession,
    inventory_audit_id: Optional[int] = None,
    location_filter: Optional[str] = None,
    days_since_last_seen: Optional[int] = None,
) -> list[dict]:
    missing_items = []

    if inventory_audit_id:
        # Get items expected in audit but not scanned
        audit_result = await db.execute(
            select(InventoryAudit).where(InventoryAudit.id == inventory_audit_id)
        )
        audit = audit_result.scalar_one_or_none()
        if not audit:
            raise ResourceNotFoundError(
                code=ErrorCode.RESOURCE_NOT_FOUND, message="Audit not found"
            )

        # Get all scanned item copy IDs
        scanned_result = await db.execute(
            select(AuditScan.item_copy_id).where(AuditScan.audit_id == inventory_audit_id)
        )
        scanned_ids = set(row[0] for row in scanned_result.all())

        # Get expected items (not withdrawn, matching location filter)
        query = (
            select(ItemCopy)
            .where(ItemCopy.condition != ItemCondition.WITHDRAWN)
            .options(selectinload(ItemCopy.catalog_item))
        )
        if audit.location_filter:
            safe_loc = (
                audit.location_filter.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            )
            query = query.where(ItemCopy.location.ilike(f"%{safe_loc}%"))

        result = await db.execute(query)
        all_copies = result.scalars().all()
        unscanned_copies = [c for c in all_copies if c.id not in scanned_ids]

        if unscanned_copies:
            # Batch fetch RFID tags for all unscanned barcodes
            unscanned_barcodes = [c.barcode for c in unscanned_copies if c.barcode]
            tags_by_barcode = {}
            if unscanned_barcodes:
                tags_result = await db.execute(
                    select(RFIDTag).where(
                        RFIDTag.item_barcode.in_(unscanned_barcodes),
                        RFIDTag.is_active == True,
                    )
                )
                tags_by_barcode = {t.item_barcode: t for t in tags_result.scalars().all()}

            # Batch fetch active/overdue checkouts for all unscanned copy IDs
            unscanned_copy_ids = [c.id for c in unscanned_copies]
            checkouts_by_copy_id = {}
            if unscanned_copy_ids:
                checkouts_result = await db.execute(
                    select(Checkout).where(
                        Checkout.item_copy_id.in_(unscanned_copy_ids),
                        Checkout.status.in_([CheckoutStatus.active, CheckoutStatus.overdue]),
                    )
                )
                checkouts_by_copy_id = {
                    co.item_copy_id: co for co in checkouts_result.scalars().all()
                }

            for copy in unscanned_copies:
                tag = tags_by_barcode.get(copy.barcode)
                checkout = checkouts_by_copy_id.get(copy.id)
                missing_items.append(
                    {
                        "item_copy_id": copy.id,
                        "barcode": copy.barcode,
                        "title": copy.catalog_item.title if copy.catalog_item else "Unknown",
                        "author": copy.catalog_item.author if copy.catalog_item else None,
                        "expected_location": copy.location,
                        "last_seen_at": tag.last_read_at if tag else None,
                        "last_seen_location": None,  # Would need scan history
                        "days_missing": None,
                        "tag_id": tag.tag_id if tag else None,
                        "checkout_status": str(checkout.status) if checkout else "not_checked_out",
                    }
                )

    elif days_since_last_seen:
        # Find items with tags not scanned recently
        cutoff_date = utc_now() - timedelta(days=days_since_last_seen)

        # Use a JOIN query to fetch tags with their item copies in one roundtrip
        joined_query = (
            select(RFIDTag, ItemCopy, CatalogItem)
            .outerjoin(ItemCopy, ItemCopy.barcode == RFIDTag.item_barcode)
            .outerjoin(CatalogItem, CatalogItem.id == ItemCopy.catalog_item_id)
            .where(
                RFIDTag.is_active == True,
                or_(
                    RFIDTag.last_read_at < cutoff_date,
                    RFIDTag.last_read_at.is_(None),
                ),
            )
        )

        result = await db.execute(joined_query)
        now = utc_now()
        for tag, copy, catalog_item in result.all():
            if copy and copy.condition != ItemCondition.WITHDRAWN:
                days_missing = None
                if tag.last_read_at:
                    days_missing = (now - tag.last_read_at).days

                missing_items.append(
                    {
                        "item_copy_id": copy.id,
                        "barcode": copy.barcode,
                        "title": catalog_item.title if catalog_item else "Unknown",
                        "author": catalog_item.author if catalog_item else None,
                        "expected_location": copy.location,
                        "last_seen_at": tag.last_read_at,
                        "last_seen_location": None,
                        "days_missing": days_missing,
                        "tag_id": tag.tag_id,
                        "checkout_status": None,
                    }
                )

    else:
        # Just filter by location
        query = (
            select(ItemCopy)
            .where(ItemCopy.condition != ItemCondition.WITHDRAWN)
            .options(selectinload(ItemCopy.catalog_item))
        )
        if location_filter:
            safe_loc = location_filter.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            query = query.where(ItemCopy.location.ilike(f"%{safe_loc}%"))

        # This returns all items - might need pagination for large collections
        query = query.limit(500)

        result = await db.execute(query)
        all_copies = result.scalars().all()

        # Batch fetch RFID tags for all barcodes
        barcodes = [c.barcode for c in all_copies if c.barcode]
        tags_by_barcode = {}
        if barcodes:
            tags_result = await db.execute(
                select(RFIDTag).where(
                    RFIDTag.item_barcode.in_(barcodes),
                    RFIDTag.is_active == True,
                )
            )
            tags_by_barcode = {t.item_barcode: t for t in tags_result.scalars().all()}

        for copy in all_copies:
            tag = tags_by_barcode.get(copy.barcode)
            if not tag:
                # Item without RFID tag
                missing_items.append(
                    {
                        "item_copy_id": copy.id,
                        "barcode": copy.barcode,
                        "title": copy.catalog_item.title if copy.catalog_item else "Unknown",
                        "author": copy.catalog_item.author if copy.catalog_item else None,
                        "expected_location": copy.location,
                        "last_seen_at": None,
                        "last_seen_location": None,
                        "days_missing": None,
                        "tag_id": None,
                        "checkout_status": None,
                    }
                )

    return missing_items
