# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""RFID batch checkout and checkin."""

from typing import Optional
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from ..core.error_codes import ErrorCode
from ..core.exceptions import (
    APIError,
    ResourceNotFoundError,
)
from ..models.catalog import ItemStatus
from ..models.circulation import Checkout, CheckoutStatus
from ..models.rfid import (
    RFIDSessionType,
)
from ..models.user import User
from .checkout_service import create_checkout, return_checkout, send_pending_hold_notification
from app.core.datetime_utils import utc_now
from app.services.rfid_core_service import create_session, record_scan, resolve_tag_to_item


# ============ Batch Checkout ============


async def batch_checkout(
    db: AsyncSession,
    reader_id: int,
    patron_id: int,
    tag_ids: list[str],
    operator: User,
    progress_callback: Optional[callable] = None,
) -> dict:
    # Get patron
    patron_result = await db.execute(select(User).where(User.id == patron_id))
    patron = patron_result.scalar_one_or_none()
    if not patron:
        raise ResourceNotFoundError(code=ErrorCode.PATRON_NOT_FOUND, message="Patron not found")

    # Create session
    session = await create_session(
        db=db,
        session_type=RFIDSessionType.BATCH_CHECKOUT,
        reader_id=reader_id,
        operator=operator,
        patron_id=patron_id,
    )

    results = []
    successful = 0
    failed = 0
    total = len(tag_ids)

    for idx, tag_id in enumerate(tag_ids):
        result = await _process_single_checkout(db, session.id, tag_id, patron, operator)
        results.append(result)
        if result["success"]:
            successful += 1
        else:
            failed += 1

        # Broadcast progress if callback provided
        if progress_callback:
            await progress_callback(
                session.id, total, idx + 1, successful, failed, {"tag_id": tag_id, **result}
            )

    # Update session stats
    session.tags_processed = successful
    session.tags_failed = failed

    # End session
    session.is_active = False
    session.ended_at = utc_now()

    return {
        "session_id": session.id,
        "patron_id": patron_id,
        "total_items": len(tag_ids),
        "successful": successful,
        "failed": failed,
        "results": results,
    }


async def _process_single_checkout(
    db: AsyncSession,
    session_id: int,
    tag_id: str,
    patron: User,
    operator: User,
) -> dict:
    # Record scan
    scan = await record_scan(db, session_id, tag_id)

    # Try to resolve tag
    tag_data = await resolve_tag_to_item(db, tag_id)

    if not tag_data:
        scan.processed = True
        scan.process_result = "tag_not_found"
        scan.error_message = "Tag not registered in system"
        return {
            "tag_id": tag_id,
            "item_barcode": None,
            "item_title": None,
            "success": False,
            "message": "Tag not registered in system",
            "checkout_id": None,
            "due_date": None,
        }

    tag, copy, catalog_item = tag_data

    # Check if item is available
    if catalog_item.status != ItemStatus.available:
        scan.processed = True
        scan.process_result = "not_available"
        scan.error_message = f"Item not available (status: {catalog_item.status})"
        return {
            "tag_id": tag_id,
            "item_barcode": copy.barcode,
            "item_title": catalog_item.title,
            "success": False,
            "message": f"Item not available (status: {catalog_item.status})",
            "checkout_id": None,
            "due_date": None,
        }

    try:
        # Create checkout bound to the scanned copy so the per-copy
        # guard and distributed lock actually cover this copy.
        checkout_result = await create_checkout(
            user=patron,
            item_id=catalog_item.id,
            db=db,
            item_copy_id=copy.id,
        )
        checkout = checkout_result.checkout

        # Desensitize tag (turn off security)
        tag.security_bit = False
        tag.updated_at = utc_now()

        scan.processed = True
        scan.process_result = "checkout_success"
        scan.processed_at = utc_now()

        # Release checkout lock after DB work is prepared
        # (get_db auto-commit will finalize the transaction)
        await checkout_result.release_lock()

        return {
            "tag_id": tag_id,
            "item_barcode": copy.barcode,
            "item_title": catalog_item.title,
            "success": True,
            "message": "Checkout successful",
            "checkout_id": checkout.id,
            "due_date": checkout.due_date,
        }
    except APIError as e:
        scan.processed = True
        scan.process_result = "checkout_failed"
        scan.error_message = e.message
        return {
            "tag_id": tag_id,
            "item_barcode": copy.barcode,
            "item_title": catalog_item.title,
            "success": False,
            "message": e.message,
            "checkout_id": None,
            "due_date": None,
        }


# ============ Batch Checkin ============


async def batch_checkin(
    db: AsyncSession,
    reader_id: int,
    tag_ids: list[str],
    operator: User,
    progress_callback: Optional[callable] = None,
) -> dict:
    # Create session
    session = await create_session(
        db=db,
        session_type=RFIDSessionType.BATCH_CHECKIN,
        reader_id=reader_id,
        operator=operator,
    )

    results = []
    successful = 0
    failed = 0
    items_with_holds = 0
    items_with_fines = 0
    total = len(tag_ids)

    for idx, tag_id in enumerate(tag_ids):
        result = await _process_single_checkin(db, session.id, tag_id, operator)
        results.append(result)
        if result["success"]:
            successful += 1
            if result.get("next_hold_patron"):
                items_with_holds += 1
            if result.get("fine_amount"):
                items_with_fines += 1
        else:
            failed += 1

        # Broadcast progress if callback provided
        if progress_callback:
            await progress_callback(
                session.id, total, idx + 1, successful, failed, {"tag_id": tag_id, **result}
            )

    # Update session stats
    session.tags_processed = successful
    session.tags_failed = failed

    # End session
    session.is_active = False
    session.ended_at = utc_now()

    return {
        "session_id": session.id,
        "total_items": len(tag_ids),
        "successful": successful,
        "failed": failed,
        "items_with_holds": items_with_holds,
        "items_with_fines": items_with_fines,
        "results": results,
    }


async def _process_single_checkin(
    db: AsyncSession,
    session_id: int,
    tag_id: str,
    operator: User,
) -> dict:
    # Record scan
    scan = await record_scan(db, session_id, tag_id)

    # Try to resolve tag
    tag_data = await resolve_tag_to_item(db, tag_id)

    if not tag_data:
        scan.processed = True
        scan.process_result = "tag_not_found"
        scan.error_message = "Tag not registered in system"
        return {
            "tag_id": tag_id,
            "item_barcode": None,
            "item_title": None,
            "success": False,
            "message": "Tag not registered in system",
            "was_overdue": False,
            "fine_amount": None,
            "next_hold_patron": None,
        }

    tag, copy, catalog_item = tag_data

    # Find active checkout for this item
    checkout_result = await db.execute(
        select(Checkout)
        .where(
            Checkout.item_id == catalog_item.id,
            Checkout.status.in_([CheckoutStatus.active, CheckoutStatus.overdue]),
        )
        .options(selectinload(Checkout.user))
        .with_for_update()
    )
    checkout = checkout_result.scalar_one_or_none()

    if not checkout:
        # Item wasn't checked out - just resensitize
        tag.security_bit = True
        tag.updated_at = utc_now()

        scan.processed = True
        scan.process_result = "not_checked_out"
        return {
            "tag_id": tag_id,
            "item_barcode": copy.barcode,
            "item_title": catalog_item.title,
            "success": True,
            "message": "Item was not checked out - resensitized",
            "was_overdue": False,
            "fine_amount": None,
            "next_hold_patron": None,
        }

    # Check for overdue
    was_overdue = checkout.status == CheckoutStatus.overdue or checkout.due_date < utc_now()
    fine_amount = None

    try:
        # Process return
        ret_result = await return_checkout(checkout, db, operator)
        item = ret_result.item

        # Check for fines
        if was_overdue:
            # Fine may have been created by return_checkout
            from ..models.fine import Fine, FineStatus

            fine_result = await db.execute(
                select(Fine).where(
                    Fine.checkout_id == checkout.id,
                    Fine.status == FineStatus.unpaid,
                )
            )
            fine = fine_result.scalar_one_or_none()
            if fine:
                fine_amount = float(fine.amount)

        # Resensitize tag
        tag.security_bit = True
        tag.updated_at = utc_now()

        # Check for next hold
        next_hold_patron = None
        if item and item.status == ItemStatus.on_hold:
            from ..models.circulation import Hold, HoldStatus

            hold_result = await db.execute(
                select(Hold)
                .where(Hold.item_id == catalog_item.id, Hold.status == HoldStatus.ready)
                .options(selectinload(Hold.user))
            )
            hold = hold_result.scalar_one_or_none()
            if hold and hold.user:
                next_hold_patron = f"{hold.user.first_name} {hold.user.last_name}"

        scan.processed = True
        scan.process_result = "checkin_success"
        scan.processed_at = utc_now()

        # Send hold-ready notification after all DB work is prepared
        # (caller is responsible for commit, but RFID operations commit
        # via get_db auto-commit so notification goes out post-flush)
        await send_pending_hold_notification(ret_result.pending_notification)

        return {
            "tag_id": tag_id,
            "item_barcode": copy.barcode,
            "item_title": catalog_item.title,
            "success": True,
            "message": "Checkin successful",
            "was_overdue": was_overdue,
            "fine_amount": fine_amount,
            "next_hold_patron": next_hold_patron,
        }
    except APIError as e:
        scan.processed = True
        scan.process_result = "checkin_failed"
        scan.error_message = e.message
        return {
            "tag_id": tag_id,
            "item_barcode": copy.barcode,
            "item_title": catalog_item.title,
            "success": False,
            "message": e.message,
            "was_overdue": False,
            "fine_amount": None,
            "next_hold_patron": None,
        }
