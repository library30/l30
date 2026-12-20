# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Staff outreach statistics and report routes."""

from datetime import date, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from ....core.database import get_db
from ....core.logging import get_logger
from ....models.outreach import (
    OutreachPartner,
    OutreachDeposit,
    OutreachVisit,
    InstitutionalCard,
    BulkCheckout,
    VisitStatus,
    BulkCheckoutStatus,
    DepositStatus,
    InstitutionalCardStatus,
)
from ....models.user import User
from ....schemas.outreach import (
    OutreachStatisticsResponse,
)
from ..dependencies import require_staff, require_admin

logger = get_logger(__name__)

router = APIRouter()


# =============================================================================
# Statistics & Reports
# =============================================================================


@router.post("/statistics/regenerate")
async def regenerate_statistics(
    period_start: date,
    period_end: date,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    """Regenerate outreach statistics for a specific period (Admin only)."""
    from ....services.outreach_service import (
        generate_monthly_outreach_statistics,
        sync_outreach_to_program_statistics,
    )

    stats = await generate_monthly_outreach_statistics(
        db, period_start, period_end, generated_by_id=current_user.id
    )

    await sync_outreach_to_program_statistics(db, period_start, period_end)

    logger.info(
        f"Regenerated outreach statistics for {period_start} to {period_end}",
        extra={"user_id": current_user.id},
    )

    return OutreachStatisticsResponse.model_validate(stats)


@router.get("/reports/partner-activity")
async def get_partner_activity_report(
    partner_id: int,
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Get detailed activity report for a specific partner."""
    # Default to last 12 months
    if not end_date:
        end_date = date.today()
    if not start_date:
        start_date = end_date - timedelta(days=365)

    # Get partner
    partner_query = select(OutreachPartner).where(OutreachPartner.id == partner_id)
    partner = (await db.execute(partner_query)).scalar_one_or_none()
    if not partner:
        raise HTTPException(status_code=404, detail="Partner not found")

    # Visit statistics
    visits_query = select(OutreachVisit).where(
        OutreachVisit.partner_id == partner_id,
        OutreachVisit.scheduled_date >= start_date,
        OutreachVisit.scheduled_date <= end_date,
    )
    visits_result = await db.execute(visits_query)
    visits = visits_result.scalars().all()

    completed_visits = [v for v in visits if v.status == VisitStatus.COMPLETED.value]
    total_attendees = sum(v.actual_attendees or 0 for v in completed_visits)
    total_cards_issued = sum(v.new_cards_issued or 0 for v in completed_visits)

    # Bulk checkout statistics
    checkouts_query = select(BulkCheckout).where(
        BulkCheckout.partner_id == partner_id,
        BulkCheckout.checkout_date >= start_date,
        BulkCheckout.checkout_date <= end_date,
    )
    checkouts_result = await db.execute(checkouts_query)
    checkouts = checkouts_result.scalars().all()

    total_items_checked_out = sum(c.total_items for c in checkouts)
    total_items_returned = sum(c.items_returned for c in checkouts)
    total_items_lost = sum(c.items_lost for c in checkouts)

    # Deposit statistics
    deposits_query = select(OutreachDeposit).where(
        OutreachDeposit.partner_id == partner_id,
        OutreachDeposit.collected_date >= start_date,
        OutreachDeposit.collected_date <= end_date,
    )
    deposits_result = await db.execute(deposits_query)
    deposits = deposits_result.scalars().all()

    total_deposits = sum(d.amount for d in deposits)
    total_refunds = sum(d.amount_refunded for d in deposits)
    total_applied = sum(d.amount_applied for d in deposits)

    # Institutional card statistics
    cards_query = select(InstitutionalCard).where(InstitutionalCard.partner_id == partner_id)
    cards_result = await db.execute(cards_query)
    cards = cards_result.scalars().all()

    total_card_checkouts = sum(c.total_checkouts for c in cards)

    return {
        "partner": {
            "id": partner.id,
            "name": partner.name,
            "type": partner.partner_type,
            "status": partner.status,
        },
        "period": {"start_date": start_date.isoformat(), "end_date": end_date.isoformat()},
        "visits": {
            "total": len(visits),
            "completed": len(completed_visits),
            "cancelled": len([v for v in visits if v.status == VisitStatus.CANCELLED.value]),
            "total_attendees": total_attendees,
            "cards_issued": total_cards_issued,
            "average_attendance": total_attendees / len(completed_visits)
            if completed_visits
            else 0,
        },
        "bulk_checkouts": {
            "total": len(checkouts),
            "items_checked_out": total_items_checked_out,
            "items_returned": total_items_returned,
            "items_lost": total_items_lost,
            "return_rate": (total_items_returned / total_items_checked_out * 100)
            if total_items_checked_out
            else 0,
        },
        "deposits": {
            "total_collected": total_deposits,
            "total_refunded": total_refunds,
            "total_applied": total_applied,
            "net_held": total_deposits - total_refunds - total_applied,
        },
        "institutional_cards": {
            "count": len(cards),
            "active": len([c for c in cards if c.status == InstitutionalCardStatus.ACTIVE.value]),
            "total_checkouts": total_card_checkouts,
        },
    }


@router.get("/reports/overdue-summary")
async def get_overdue_summary(
    db: AsyncSession = Depends(get_db), current_user: User = Depends(require_staff)
):
    """Get summary of all overdue bulk checkouts."""
    today = date.today()

    query = (
        select(BulkCheckout)
        .options(selectinload(BulkCheckout.partner))
        .where(
            BulkCheckout.status.in_(
                [BulkCheckoutStatus.ACTIVE.value, BulkCheckoutStatus.OVERDUE.value]
            ),
            BulkCheckout.due_date < today,
        )
        .order_by(BulkCheckout.due_date)
    )

    result = await db.execute(query)
    overdue_checkouts = result.scalars().all()

    summary = []
    total_items_overdue = 0
    for checkout in overdue_checkouts:
        days_overdue = (today - checkout.due_date).days
        items_outstanding = checkout.total_items - checkout.items_returned - checkout.items_lost
        total_items_overdue += items_outstanding

        summary.append(
            {
                "checkout_id": checkout.id,
                "checkout_name": checkout.checkout_name,
                "partner_name": checkout.partner.name if checkout.partner else "Unknown",
                "requestor": checkout.requestor_name,
                "requestor_email": checkout.requestor_email,
                "due_date": checkout.due_date.isoformat(),
                "days_overdue": days_overdue,
                "total_items": checkout.total_items,
                "items_returned": checkout.items_returned,
                "items_outstanding": items_outstanding,
            }
        )

    return {
        "total_overdue_checkouts": len(overdue_checkouts),
        "total_items_overdue": total_items_overdue,
        "checkouts": summary,
    }


@router.get("/reports/deposit-summary")
async def get_deposit_summary(
    db: AsyncSession = Depends(get_db), current_user: User = Depends(require_staff)
):
    """Get summary of all held deposits."""
    query = (
        select(OutreachDeposit)
        .options(selectinload(OutreachDeposit.partner))
        .where(OutreachDeposit.status == DepositStatus.HELD.value)
        .order_by(OutreachDeposit.expiry_date)
    )

    result = await db.execute(query)
    deposits = result.scalars().all()

    today = date.today()
    total_held = 0.0
    expiring_soon = []
    expired = []

    for deposit in deposits:
        remaining = deposit.amount - deposit.amount_applied - deposit.amount_refunded
        total_held += remaining

        deposit_info = {
            "deposit_id": deposit.id,
            "partner_name": deposit.partner.name if deposit.partner else "Unknown",
            "amount": deposit.amount,
            "remaining": remaining,
            "collected_date": deposit.collected_date.isoformat(),
            "expiry_date": deposit.expiry_date.isoformat() if deposit.expiry_date else None,
        }

        if deposit.expiry_date:
            days_until_expiry = (deposit.expiry_date - today).days
            if days_until_expiry < 0:
                expired.append({**deposit_info, "days_expired": abs(days_until_expiry)})
            elif days_until_expiry <= 30:
                expiring_soon.append({**deposit_info, "days_until_expiry": days_until_expiry})

    return {
        "total_deposits_held": len(deposits),
        "total_amount_held": total_held,
        "expired_deposits": expired,
        "expiring_within_30_days": expiring_soon,
    }
