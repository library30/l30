# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Book drop fast processing routes: scan, destination summary, claims returned, damage check."""

from app.core.logging import get_logger

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from ...core.database import get_db
from ...core.shortcuts import get_or_404
from ...models.book_drop import (
    CheckInSessionStatus,
    CheckInResult,
    ExceptionType,
    SortDestination,
)
from ...models.user import User
from ...models.inventory import ItemCopy
from ...schemas.book_drop import (
    FastProcessingScanRequest,
    FastProcessingResponse,
    DestinationSummary,
    ClaimsReturnedResolution,
    DamageCheckRequirement,
)
from ...services.book_drop_service import BookDropService
from .dependencies import require_staff

logger = get_logger(__name__)

router = APIRouter()


# =============================================================================
# Fast Processing Endpoints
# =============================================================================


@router.post("/sessions/{session_id}/fast-scan", response_model=FastProcessingResponse)
async def fast_processing_scan(
    session_id: int,
    data: FastProcessingScanRequest,
    staff_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """
    Fast continuous scanning endpoint for book drop processing.

    This endpoint:
    - Processes items continuously without stopping
    - Auto-detects holds (yellow cue)
    - Auto-detects transit items (blue cue)
    - Returns visual/audio sorting cues
    - Only prompts for damage check if needed
    - Provides running count by destination
    """
    service = BookDropService(db)

    # Get session
    session = await service.get_session(session_id)
    if not session:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")

    if session.status != CheckInSessionStatus.ACTIVE:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Session is not active")

    try:
        # Process check-in
        result = await service.process_checkin(
            session=session,
            barcode=data.barcode,
            staff=staff_user,
            condition_status=data.damage_status if data.check_damage else None,
        )
        await db.commit()

        # Get item details
        hold_patron_name = None
        if result.item_copy_id:
            item_result = await db.execute(
                select(ItemCopy)
                .options(selectinload(ItemCopy.catalog_item))
                .where(ItemCopy.id == result.item_copy_id)
            )
            item_copy = item_result.scalar_one_or_none()
            if item_copy and item_copy.catalog_item:
                pass  # item details loaded into session

        if result.hold_patron_id:
            hold_patron_result = await db.execute(
                select(User).where(User.id == result.hold_patron_id)
            )
            hold_patron = hold_patron_result.scalar_one_or_none()
            if hold_patron:
                hold_patron_name = f"{hold_patron.first_name} {hold_patron.last_name}"

        # Get patron holds count for interrupt modal (if this was a checkout return)
        patron_id = None
        patron_name = None
        patron_holds_count = 0
        if result.checkout and result.checkout.user:
            patron = result.checkout.user
            patron_id = patron.id
            patron_name = f"{patron.first_name} {patron.last_name}"
            patron_holds_count = await service.count_patron_ready_holds(patron.id)

        # Determine sort color and sound based on destination
        sort_color = "green"  # Default: shelve
        sort_sound = "shelve"

        if result.sort_destination == SortDestination.HOLD_SHELF:
            sort_color = "yellow"
            sort_sound = "holds"
        elif result.sort_destination == SortDestination.TRANSIT:
            sort_color = "blue"
            sort_sound = "transit"
        elif result.sort_destination in [
            SortDestination.EXCEPTION,
            SortDestination.CONDITION_CHECK,
        ]:
            sort_color = "red"
            sort_sound = "exception"

        # Get destination summary
        summary_data = await service.get_destination_summary(session_id)
        summary = DestinationSummary(**summary_data)

        # Check if damage check is required
        exceptions = (
            await service._check_for_exceptions(result.checkout, result.item_copy)
            if result.checkout and result.item_copy
            else []
        )
        requires_damage_check = service.should_prompt_damage_check(result, exceptions)

        return FastProcessingResponse(
            check_in_result_id=result.id,
            barcode=result.barcode,
            status=result.status,
            sort_destination=result.sort_destination,
            sort_color=sort_color,
            sort_sound=sort_sound,
            hold_patron_name=hold_patron_name,
            destination_branch_id=result.destination_branch_id,
            destination_branch=result.destination_branch,
            requires_damage_check=requires_damage_check and not data.check_damage,
            exception_message=result.exception_message,
            destination_summary=summary,
            patron_id=patron_id,
            patron_name=patron_name,
            patron_holds_count=patron_holds_count,
        )

    except Exception as e:
        logger.error(f"Fast scan failed for {data.barcode}: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Fast scan processing failed"
        ) from e


@router.get("/sessions/{session_id}/destination-summary", response_model=DestinationSummary)
async def get_destination_summary(
    session_id: int,
    staff_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """
    Get running count by destination for a check-in session.

    Returns the count of items destined for: shelve, holds, transit, exceptions
    """
    service = BookDropService(db)
    session = await service.get_session(session_id)

    if not session:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")

    try:
        summary_data = await service.get_destination_summary(session_id)
        return DestinationSummary(**summary_data)

    except Exception as e:
        logger.error(f"Failed to get destination summary: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to get destination summary",
        ) from e


@router.post("/check-in-results/{result_id}/resolve-claims-returned")
async def resolve_claims_returned(
    result_id: int,
    data: ClaimsReturnedResolution,
    staff_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """
    Resolve claims returned exception inline during fast processing.

    Marks the exception as resolved with notes.
    """
    service = BookDropService(db)

    try:
        # Get the check-in result
        result = await get_or_404(db, CheckInResult, result_id, "Check-in result not found")

        # Mark as resolved
        await service.mark_claims_returned_resolved(result, data.resolution_notes, staff_user)
        await db.commit()

        logger.info(f"Claims returned resolved for result {result_id}")

        return {"status": "resolved", "result_id": result_id}

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to resolve claims returned: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to resolve claims returned",
        ) from e


@router.get(
    "/check-in-results/{result_id}/damage-check-required", response_model=DamageCheckRequirement
)
async def get_damage_check_requirement(
    result_id: int,
    staff_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """
    Check if damage check is required for a check-in result.

    Only returns True if item is flagged as damaged or returned after loss.
    """
    try:
        result_query = await db.execute(
            select(CheckInResult)
            .options(selectinload(CheckInResult.item_copy))
            .where(CheckInResult.id == result_id)
        )
        result = result_query.scalar_one_or_none()

        if not result:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Check-in result not found"
            )

        # Determine if damage check is needed
        item_title = None
        requires_check = False
        reason = None

        if result.item_copy and result.item_copy.catalog_item:
            item_title = result.item_copy.catalog_item.title

        # Check exceptions
        if result.exception_type:
            if result.exception_type in [
                ExceptionType.DAMAGED_ITEM,
                ExceptionType.LOST_ITEM_RETURNED,
            ]:
                requires_check = True
                reason = f"Item has {str(result.exception_type)} exception"

        return DamageCheckRequirement(
            check_in_result_id=result_id,
            barcode=result.barcode,
            requires_check=requires_check,
            reason=reason,
            item_title=item_title,
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to check damage requirement: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to check damage requirement",
        ) from e
