# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Book drop check-in routes: single, batch, book drop processing, session results."""

from app.core.logging import get_logger
from decimal import Decimal
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from ...core.database import get_db
from ...models.book_drop import (
    CheckInSessionStatus,
    CheckInResultStatus,
)
from ...models.user import User
from ...models.inventory import ItemCopy
from ...schemas.book_drop import (
    BatchCheckInRequest,
    SingleCheckInRequest,
    CheckInResultResponse,
    BatchCheckInResponse,
    BookDropCheckInRequest,
    BookDropCheckInResponse,
)
from ...services.book_drop_service import BookDropService
from ...services.batch_checkin_service import BatchCheckInService
from .dependencies import require_staff

logger = get_logger(__name__)

router = APIRouter()


# =============================================================================
# Check-in Operations
# =============================================================================


@router.post("/sessions/{session_id}/checkin", response_model=CheckInResultResponse)
async def checkin_single_item(
    session_id: int,
    data: SingleCheckInRequest,
    staff_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """
    Check in a single item within a session.

    This is the primary endpoint for real-time check-in operations.
    """
    service = BookDropService(db)

    # Get session
    session = await service.get_session(session_id)
    if not session:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")

    if session.status != CheckInSessionStatus.ACTIVE:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Session is not active")

    try:
        result = await service.process_checkin(
            session=session,
            barcode=data.barcode,
            staff=staff_user,
            condition_status=data.condition_status,
            condition_notes=data.condition_notes,
            override_backdate=data.override_backdate,
        )
        await db.commit()

        # Build response with item details
        item_title = None
        item_author = None
        hold_patron_name = None

        if result.item_copy_id:
            item_result = await db.execute(
                select(ItemCopy)
                .options(selectinload(ItemCopy.catalog_item))
                .where(ItemCopy.id == result.item_copy_id)
            )
            item_copy = item_result.scalar_one_or_none()
            if item_copy and item_copy.catalog_item:
                item_title = item_copy.catalog_item.title
                item_author = item_copy.catalog_item.author

        if result.hold_patron_id:
            hold_patron_result = await db.execute(
                select(User).where(User.id == result.hold_patron_id)
            )
            hold_patron = hold_patron_result.scalar_one_or_none()
            if hold_patron:
                hold_patron_name = f"{hold_patron.first_name} {hold_patron.last_name}"

        return CheckInResultResponse(
            id=result.id,
            barcode=result.barcode,
            status=result.status,
            item_copy_id=result.item_copy_id,
            checkout_id=result.checkout_id,
            item_title=item_title,
            item_author=item_author,
            sort_destination=result.sort_destination,
            sort_bin=result.sort_bin,
            hold_id=result.hold_id,
            hold_patron_name=hold_patron_name,
            destination_branch_id=result.destination_branch_id,
            destination_branch=result.destination_branch,
            checked_in_at=result.checked_in_at,
            effective_checkin_time=result.effective_checkin_time,
            was_overdue=result.was_overdue,
            overdue_days=result.overdue_days,
            fine_amount=result.fine_amount or Decimal(0),
            fine_waived_by_backdate=result.fine_waived_by_backdate,
            condition_checked=result.condition_checked,
            condition_status=result.condition_status,
            exception_type=result.exception_type,
            exception_message=result.exception_message,
        )

    except Exception as e:
        logger.error(f"Check-in failed for {data.barcode}: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Check-in failed"
        ) from e


@router.post("/sessions/{session_id}/batch", response_model=BatchCheckInResponse)
async def checkin_batch(
    session_id: int,
    data: BatchCheckInRequest,
    staff_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """
    Check in multiple items in batch.

    Optimized for high-volume processing. Returns all results including
    items requiring special handling (holds, transits, exceptions).
    """
    book_drop_service = BookDropService(db)
    batch_service = BatchCheckInService(db)

    # Get session
    session = await book_drop_service.get_session(session_id)
    if not session:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")

    if session.status != CheckInSessionStatus.ACTIVE:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Session is not active")

    try:
        result = await batch_service.process_batch(
            session=session,
            items=data.items,
            staff=staff_user,
            skip_condition_check=data.skip_condition_check,
            override_backdate=data.override_backdate,
        )

        # Build response
        all_results = []
        for r in result.results:
            all_results.append(
                CheckInResultResponse(
                    id=r.id,
                    barcode=r.barcode,
                    status=r.status,
                    item_copy_id=r.item_copy_id,
                    checkout_id=r.checkout_id,
                    sort_destination=r.sort_destination,
                    sort_bin=r.sort_bin,
                    hold_id=r.hold_id,
                    destination_branch_id=r.destination_branch_id,
                    destination_branch=r.destination_branch,
                    checked_in_at=r.checked_in_at,
                    effective_checkin_time=r.effective_checkin_time,
                    was_overdue=r.was_overdue,
                    overdue_days=r.overdue_days,
                    fine_amount=r.fine_amount or Decimal(0),
                    fine_waived_by_backdate=r.fine_waived_by_backdate,
                    condition_checked=r.condition_checked,
                    condition_status=r.condition_status,
                    exception_type=r.exception_type,
                    exception_message=r.exception_message,
                )
            )

        # Categorize results for UI
        items_with_holds = [r for r in all_results if r.hold_id]
        items_for_transit = [r for r in all_results if r.destination_branch]
        items_with_exceptions = [r for r in all_results if r.exception_type]

        return BatchCheckInResponse(
            session_id=session_id,
            processed_count=result.processed_count,
            successful_count=result.successful_count,
            holds_trapped=result.holds_trapped,
            transits_created=result.transits_created,
            exceptions_count=result.exceptions_count,
            results=all_results,
            items_with_holds=items_with_holds,
            items_for_transit=items_for_transit,
            items_with_exceptions=items_with_exceptions,
        )

    except Exception as e:
        logger.error(f"Batch check-in failed: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Batch check-in failed"
        ) from e


@router.post("/process-book-drop", response_model=BookDropCheckInResponse)
async def process_book_drop(
    data: BookDropCheckInRequest,
    staff_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """
    Process items from a specific book drop.

    Automatically applies the book drop's backdating configuration.
    Use this when processing all items from a physical book drop.
    """
    book_drop_service = BookDropService(db)
    batch_service = BatchCheckInService(db)

    # Get book drop
    book_drop = await book_drop_service.get_book_drop(data.book_drop_id)
    if not book_drop:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Book drop not found")

    try:
        result = await batch_service.process_book_drop(
            book_drop=book_drop,
            items=data.items,
            staff=staff_user,
            apply_backdating=data.apply_backdating,
            calculate_backdate_from=data.calculate_backdate_from,
        )

        # Build response
        all_results = []
        fines_waived_count = 0
        fines_waived_amount = Decimal(0)

        for r in result.results:
            if r.fine_waived_by_backdate:
                fines_waived_count += 1
                fines_waived_amount += r.fine_amount or Decimal(0)

            all_results.append(
                CheckInResultResponse(
                    id=r.id,
                    barcode=r.barcode,
                    status=r.status,
                    item_copy_id=r.item_copy_id,
                    checkout_id=r.checkout_id,
                    sort_destination=r.sort_destination,
                    sort_bin=r.sort_bin,
                    hold_id=r.hold_id,
                    destination_branch_id=r.destination_branch_id,
                    destination_branch=r.destination_branch,
                    checked_in_at=r.checked_in_at,
                    effective_checkin_time=r.effective_checkin_time,
                    was_overdue=r.was_overdue,
                    overdue_days=r.overdue_days,
                    fine_amount=r.fine_amount or Decimal(0),
                    fine_waived_by_backdate=r.fine_waived_by_backdate,
                    condition_checked=r.condition_checked,
                    condition_status=r.condition_status,
                    exception_type=r.exception_type,
                    exception_message=r.exception_message,
                )
            )

        # Get session info
        session = await book_drop_service.get_session(result.session_id)

        return BookDropCheckInResponse(
            book_drop_id=book_drop.id,
            book_drop_name=book_drop.name,
            session_id=result.session_id,
            backdated_to=session.backdate_to if session else None,
            fines_waived_count=fines_waived_count,
            fines_waived_amount=fines_waived_amount,
            processed_count=result.processed_count,
            successful_count=result.successful_count,
            holds_trapped=result.holds_trapped,
            transits_created=result.transits_created,
            exceptions_count=result.exceptions_count,
            results=all_results,
        )

    except Exception as e:
        logger.error(f"Book drop processing failed: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Book drop processing failed"
        ) from e


# =============================================================================
# Session Results
# =============================================================================


@router.get("/sessions/{session_id}/results", response_model=list[CheckInResultResponse])
async def get_session_results(
    session_id: int,
    status_filter: Optional[CheckInResultStatus] = Query(None, alias="status"),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    staff_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """Get check-in results for a session."""
    service = BookDropService(db)
    results = await service.get_session_results(
        session_id=session_id, status_filter=status_filter, limit=limit, offset=offset
    )

    # Build response
    response = []
    for r in results:
        response.append(
            CheckInResultResponse(
                id=r.id,
                barcode=r.barcode,
                status=r.status,
                item_copy_id=r.item_copy_id,
                checkout_id=r.checkout_id,
                sort_destination=r.sort_destination,
                sort_bin=r.sort_bin,
                hold_id=r.hold_id,
                destination_branch_id=r.destination_branch_id,
                destination_branch=r.destination_branch,
                checked_in_at=r.checked_in_at,
                effective_checkin_time=r.effective_checkin_time,
                was_overdue=r.was_overdue,
                overdue_days=r.overdue_days,
                fine_amount=r.fine_amount or Decimal(0),
                fine_waived_by_backdate=r.fine_waived_by_backdate,
                condition_checked=r.condition_checked,
                condition_status=r.condition_status,
                exception_type=r.exception_type,
                exception_message=r.exception_message,
            )
        )

    return response
