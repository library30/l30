# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Staff patron account routes: deceased patron handling and estate follow-up."""

from app.core.logging import get_logger
from datetime import datetime, timezone
from decimal import Decimal
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ....core.config import get_settings
from ....core.database import get_db
from ....core.shortcuts import get_or_404
from ....core.email import send_email, COLORS
from ....core.rate_limit import limiter
from ....models.catalog import CatalogItem
from ....models.circulation import Checkout, CheckoutStatus, Hold, HoldStatus
from ....models.fine import Fine, FineStatus
from ....models.user import (
    User,
    UserRole,
    PatronStatus,
)
from ..dependencies import require_staff, require_admin
from .patrons_account_schemas import (
    DeceasedPatronResponse,
    EstateOutstandingItemsResponse,
    MarkDeceasedRequest,
)

settings = get_settings()
logger = get_logger(__name__)

router = APIRouter()


# =============================================================================
# Deceased Patron Handling Endpoints
# =============================================================================


@router.post("/{patron_id}/mark-deceased", response_model=DeceasedPatronResponse)
@limiter.limit("10/minute")
async def mark_patron_deceased(
    request: Request,
    patron_id: int,
    deceased_request: MarkDeceasedRequest,
    staff_user: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """
    Mark a patron as deceased.

    This is a sensitive operation that:
    - Changes patron status to DECEASED
    - Blocks all circulation operations
    - Preserves account data for records
    - Flags outstanding items/fines for estate follow-up
    - Optionally stores estate contact information
    - Sends notification to estate contact if email provided

    Requires admin privileges due to the sensitive nature of this operation.
    """
    # Get patron
    patron = await get_or_404(db, User, patron_id, "Patron not found")

    if patron.role not in [UserRole.PATRON, UserRole.CHILD, UserRole.BOOKMOBILE, UserRole.HOMEBOND]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Can only mark patron accounts as deceased (not staff accounts)",
        )

    if patron.patron_status == PatronStatus.DECEASED:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Patron is already marked as deceased"
        )

    # Check for outstanding checkouts
    checkout_result = await db.execute(
        select(Checkout).where(
            Checkout.user_id == patron_id,
            Checkout.status.in_([CheckoutStatus.active, CheckoutStatus.overdue]),
        )
    )
    outstanding_checkouts = checkout_result.scalars().all()

    # Check for outstanding holds
    hold_result = await db.execute(
        select(Hold).where(
            Hold.user_id == patron_id, Hold.status.in_([HoldStatus.pending, HoldStatus.ready])
        )
    )
    outstanding_holds = hold_result.scalars().all()

    # Calculate outstanding fines
    fines_result = await db.execute(
        select(func.sum(Fine.amount - Fine.amount_paid)).where(
            Fine.user_id == patron_id, Fine.status.in_([FineStatus.unpaid, FineStatus.partial])
        )
    )
    outstanding_fines_amount = fines_result.scalar() or Decimal("0.00")

    # Determine if estate follow-up is required
    estate_followup_required = len(outstanding_checkouts) > 0 or outstanding_fines_amount > Decimal(
        "0.00"
    )

    # Update patron record
    patron.patron_status = PatronStatus.DECEASED
    patron.is_active = False  # Also set is_active for backwards compatibility

    if deceased_request.date_of_death:
        patron.date_of_death = deceased_request.date_of_death.date()

    patron.deceased_marked_at = datetime.now(timezone.utc)
    patron.deceased_marked_by_id = staff_user.id

    # Store estate contact information
    if deceased_request.estate_contact_name:
        patron.estate_contact_name = deceased_request.estate_contact_name
    if deceased_request.estate_contact_email:
        patron.estate_contact_email = deceased_request.estate_contact_email
    if deceased_request.estate_contact_phone:
        patron.estate_contact_phone = deceased_request.estate_contact_phone

    patron.estate_followup_required = estate_followup_required
    if deceased_request.notes:
        patron.estate_followup_notes = deceased_request.notes

    # Cancel any pending/ready holds (they can no longer be fulfilled)
    for hold in outstanding_holds:
        hold.status = HoldStatus.cancelled

    # Send notification to estate contact if email provided and there are outstanding items/fines
    notification_sent = False
    if deceased_request.estate_contact_email and estate_followup_required:
        try:
            # Build list of outstanding items
            items_list = ""
            for checkout in outstanding_checkouts:
                item_result = await db.execute(
                    select(CatalogItem).where(CatalogItem.id == checkout.item_id)
                )
                item = item_result.scalar_one_or_none()
                if item:
                    items_list += f"<li>{item.title} by {item.author} (Due: {checkout.due_date.strftime('%B %d, %Y')})</li>"

            subject = f"Library Account Notice - {patron.full_name}"
            html_content = f"""
            <div style="font-family: Arial, sans-serif; max-width: 600px; margin: 0 auto;">
                <h2 style="color: {COLORS["heading"]};">Library Account Notice</h2>

                <p>Dear {deceased_request.estate_contact_name or "Estate Representative"},</p>

                <p>We are writing regarding the library account of <strong>{patron.full_name}</strong>.</p>

                <p>Our records show the following outstanding items/balances that require attention:</p>

                {"<h3>Outstanding Items:</h3><ul>" + items_list + "</ul>" if items_list else ""}

                {"<h3>Outstanding Balance:</h3><p>$" + str(outstanding_fines_amount) + "</p>" if outstanding_fines_amount > 0 else ""}

                <p>Please contact our circulation desk at your convenience to discuss how to
                resolve these matters. We understand this is a difficult time and are here to help.</p>

                <hr style="border: none; border-top: 1px solid {COLORS["divider"]}; margin: 30px 0;">
                <p style="color: #888; font-size: 12px;">
                    {settings.app_name}<br>
                    This is an automated message. Please do not reply to this email.
                </p>
            </div>
            """

            notification_sent = await send_email(
                to_email=deceased_request.estate_contact_email,
                subject=subject,
                html_content=html_content,
            )
        except Exception as e:  # noqa: BLE001  # best-effort estate notification email
            logger.error(f"Failed to send estate notification: {e}")

    await db.commit()

    logger.info(
        f"Patron {patron_id} marked as deceased by staff {staff_user.id}",
        extra={
            "patron_id": patron_id,
            "staff_id": staff_user.id,
            "outstanding_checkouts": len(outstanding_checkouts),
            "outstanding_fines": float(outstanding_fines_amount),
            "estate_followup_required": estate_followup_required,
        },
    )

    return DeceasedPatronResponse(
        message="Patron has been marked as deceased. Account is now locked.",
        patron_id=patron.id,
        patron_name=patron.full_name,
        date_of_death=patron.date_of_death,
        outstanding_checkouts=len(outstanding_checkouts),
        outstanding_holds=len(outstanding_holds),
        outstanding_fines_amount=outstanding_fines_amount,
        estate_followup_required=estate_followup_required,
        estate_contact_name=patron.estate_contact_name,
        estate_contact_email=patron.estate_contact_email,
        notification_sent=notification_sent,
    )


@router.get("/{patron_id}/estate-outstanding", response_model=EstateOutstandingItemsResponse)
async def get_estate_outstanding_items(
    patron_id: int,
    staff_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """
    Get outstanding items and fines for a deceased patron's estate.

    Returns detailed information about:
    - Outstanding checkouts (items that need to be returned)
    - Outstanding fines (amounts owed)
    - Estate contact information

    This helps staff manage estate follow-up and coordinate with family/executors.
    """
    # Get patron
    patron = await get_or_404(db, User, patron_id, "Patron not found")

    if patron.patron_status != PatronStatus.DECEASED:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This endpoint is only for deceased patron accounts",
        )

    # Get outstanding checkouts with item details
    checkout_result = await db.execute(
        select(Checkout, CatalogItem)
        .join(CatalogItem, Checkout.item_id == CatalogItem.id)
        .where(
            Checkout.user_id == patron_id,
            Checkout.status.in_([CheckoutStatus.active, CheckoutStatus.overdue]),
        )
    )
    checkouts = []
    for checkout, item in checkout_result.all():
        checkouts.append(
            {
                "checkout_id": checkout.id,
                "item_id": item.id,
                "title": item.title,
                "author": item.author,
                "barcode": item.barcode,
                "checked_out_at": checkout.checked_out_at.isoformat()
                if checkout.checked_out_at
                else None,
                "due_date": checkout.due_date.isoformat() if checkout.due_date else None,
                "status": str(checkout.status),
            }
        )

    # Get outstanding fines with details
    fines_result = await db.execute(
        select(Fine).where(
            Fine.user_id == patron_id, Fine.status.in_([FineStatus.unpaid, FineStatus.partial])
        )
    )
    fines = []
    total_fines = Decimal("0.00")
    for fine in fines_result.scalars().all():
        amount_due = fine.amount - fine.amount_paid
        total_fines += amount_due
        fines.append(
            {
                "fine_id": fine.id,
                "type": str(fine.fine_type) if fine.fine_type else "other",
                "amount": float(fine.amount),
                "amount_paid": float(fine.amount_paid),
                "amount_due": float(amount_due),
                "description": fine.description,
                "created_at": fine.created_at.isoformat() if fine.created_at else None,
            }
        )

    return EstateOutstandingItemsResponse(
        patron_id=patron.id,
        patron_name=patron.full_name,
        date_of_death=patron.date_of_death,
        estate_contact_name=patron.estate_contact_name,
        estate_contact_email=patron.estate_contact_email,
        estate_contact_phone=patron.estate_contact_phone,
        checkouts=checkouts,
        fines=fines,
        total_fines_amount=total_fines,
        notes=patron.estate_followup_notes,
    )


@router.put("/{patron_id}/estate-contact")
@limiter.limit("30/minute")
async def update_estate_contact(
    request: Request,
    patron_id: int,
    estate_contact_name: Optional[str] = None,
    estate_contact_email: Optional[str] = None,
    estate_contact_phone: Optional[str] = None,
    notes: Optional[str] = None,
    staff_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """
    Update estate contact information for a deceased patron.

    Allows staff to add or update contact information for the estate
    as new information becomes available.
    """
    # Get patron
    patron = await get_or_404(db, User, patron_id, "Patron not found")

    if patron.patron_status != PatronStatus.DECEASED:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This endpoint is only for deceased patron accounts",
        )

    # Update estate contact information
    if estate_contact_name is not None:
        patron.estate_contact_name = estate_contact_name
    if estate_contact_email is not None:
        patron.estate_contact_email = estate_contact_email
    if estate_contact_phone is not None:
        patron.estate_contact_phone = estate_contact_phone
    if notes is not None:
        patron.estate_followup_notes = notes

    await db.commit()

    logger.info(
        f"Estate contact updated for deceased patron {patron_id} by staff {staff_user.id}",
        extra={"patron_id": patron_id, "staff_id": staff_user.id},
    )

    return {
        "message": "Estate contact information updated",
        "patron_id": patron.id,
        "estate_contact_name": patron.estate_contact_name,
        "estate_contact_email": patron.estate_contact_email,
        "estate_contact_phone": patron.estate_contact_phone,
    }


@router.post("/{patron_id}/estate-resolved")
@limiter.limit("10/minute")
async def mark_estate_resolved(
    request: Request,
    patron_id: int,
    resolution_notes: Optional[str] = None,
    staff_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """
    Mark estate follow-up as resolved for a deceased patron.

    Use this when all outstanding items have been returned and
    fines have been settled or waived.
    """
    # Get patron
    patron = await get_or_404(db, User, patron_id, "Patron not found")

    if patron.patron_status != PatronStatus.DECEASED:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This endpoint is only for deceased patron accounts",
        )

    # Check if there are still outstanding items/fines
    checkout_count = await db.execute(
        select(func.count(Checkout.id)).where(
            Checkout.user_id == patron_id,
            Checkout.status.in_([CheckoutStatus.active, CheckoutStatus.overdue]),
        )
    )
    outstanding_checkouts = checkout_count.scalar() or 0

    fines_result = await db.execute(
        select(func.sum(Fine.amount - Fine.amount_paid)).where(
            Fine.user_id == patron_id, Fine.status.in_([FineStatus.unpaid, FineStatus.partial])
        )
    )
    outstanding_fines = fines_result.scalar() or Decimal("0.00")

    if outstanding_checkouts > 0 or outstanding_fines > Decimal("0.00"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cannot mark as resolved. Outstanding items: {outstanding_checkouts}, Outstanding fines: ${outstanding_fines}",
        )

    # Mark as resolved
    patron.estate_followup_required = False
    if resolution_notes:
        existing_notes = patron.estate_followup_notes or ""
        patron.estate_followup_notes = f"{existing_notes}\n\n[RESOLVED {datetime.now(timezone.utc).strftime('%Y-%m-%d')} by {staff_user.full_name}] {resolution_notes}".strip()

    await db.commit()

    logger.info(
        f"Estate followup resolved for deceased patron {patron_id} by staff {staff_user.id}",
        extra={"patron_id": patron_id, "staff_id": staff_user.id},
    )

    return {
        "message": "Estate follow-up marked as resolved",
        "patron_id": patron.id,
        "estate_followup_required": False,
    }
