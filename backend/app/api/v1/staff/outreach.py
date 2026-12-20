# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""
Staff/Admin Outreach Management API endpoints.

Provides administrative operations for outreach program management including:
- Bulk operations on partners, visits, and checkouts
- Data export in CSV/Excel formats
- Statistics regeneration
- Audit and compliance reports
"""

from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ....core.database import get_db
from ....core.logging import get_logger
from ....models.outreach import (
    OutreachPartner,
    OutreachDeposit,
    OutreachVisit,
    BulkCheckout,
    OutreachPartnerStatus,
    VisitStatus,
    BulkCheckoutStatus,
    DepositStatus,
)
from ....models.user import User
from ..dependencies import require_staff, require_admin

logger = get_logger(__name__)
from .outreach_export_routes import router as export_router
from .outreach_deposit_export_routes import router as deposit_export_router
from .outreach_report_routes import router as report_router
from .outreach_audit_routes import router as audit_router
from .outreach_notification_routes import router as notification_router

router = APIRouter(prefix="/staff/outreach", tags=["staff-outreach"])


# =============================================================================
# Bulk Operations
# =============================================================================


@router.post("/partners/bulk-status-update")
async def bulk_update_partner_status(
    partner_ids: list[int],
    new_status: OutreachPartnerStatus,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    """Bulk update status for multiple partners (Admin only)."""
    if len(partner_ids) > 100:
        raise HTTPException(status_code=400, detail="Maximum 100 items per bulk operation")
    query = select(OutreachPartner).where(OutreachPartner.id.in_(partner_ids))
    result = await db.execute(query)
    partners = result.scalars().all()

    updated_count = 0
    for partner in partners:
        partner.status = new_status.value
        updated_count += 1

    await db.commit()

    logger.info(
        f"Bulk updated {updated_count} partner statuses to {new_status.value}",
        extra={"user_id": current_user.id, "partner_ids": partner_ids},
    )

    return {"updated_count": updated_count, "new_status": new_status.value}


@router.post("/visits/bulk-cancel")
async def bulk_cancel_visits(
    visit_ids: list[int],
    cancellation_reason: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Bulk cancel multiple scheduled visits."""
    if len(visit_ids) > 100:
        raise HTTPException(status_code=400, detail="Maximum 100 items per bulk operation")
    query = select(OutreachVisit).where(
        OutreachVisit.id.in_(visit_ids),
        OutreachVisit.status.in_([VisitStatus.SCHEDULED.value, VisitStatus.CONFIRMED.value]),
    )
    result = await db.execute(query)
    visits = result.scalars().all()

    cancelled_count = 0
    for visit in visits:
        visit.status = VisitStatus.CANCELLED.value
        visit.cancellation_reason = cancellation_reason
        visit.cancelled_by_id = current_user.id
        visit.cancelled_at = datetime.now(timezone.utc)
        cancelled_count += 1

    await db.commit()

    logger.info(
        f"Bulk cancelled {cancelled_count} visits",
        extra={"user_id": current_user.id, "visit_ids": visit_ids},
    )

    return {"cancelled_count": cancelled_count}


@router.post("/bulk-checkouts/bulk-extend")
async def bulk_extend_due_dates(
    checkout_ids: list[int],
    extension_days: int = Query(..., ge=1, le=90),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Bulk extend due dates for multiple bulk checkouts."""
    query = select(BulkCheckout).where(
        BulkCheckout.id.in_(checkout_ids),
        BulkCheckout.status.in_(
            [BulkCheckoutStatus.ACTIVE.value, BulkCheckoutStatus.OVERDUE.value]
        ),
    )
    result = await db.execute(query)
    checkouts = result.scalars().all()

    extended_count = 0
    for checkout in checkouts:
        checkout.due_date = checkout.due_date + timedelta(days=extension_days)
        if checkout.status == BulkCheckoutStatus.OVERDUE.value:
            # Reset to active if extension brings it back in compliance
            if checkout.due_date >= date.today():
                checkout.status = BulkCheckoutStatus.ACTIVE.value
        extended_count += 1

    await db.commit()

    logger.info(
        f"Bulk extended {extended_count} checkout due dates by {extension_days} days",
        extra={"user_id": current_user.id, "checkout_ids": checkout_ids},
    )

    return {"extended_count": extended_count, "extension_days": extension_days}


@router.post("/deposits/bulk-forfeit")
async def bulk_forfeit_deposits(
    deposit_ids: list[int],
    reason: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    """Bulk forfeit expired deposits (Admin only)."""
    query = select(OutreachDeposit).where(
        OutreachDeposit.id.in_(deposit_ids), OutreachDeposit.status == DepositStatus.HELD.value
    )
    result = await db.execute(query)
    deposits = result.scalars().all()

    forfeited_count = 0
    total_amount = 0.0
    for deposit in deposits:
        remaining = deposit.amount - deposit.amount_applied - deposit.amount_refunded
        deposit.status = DepositStatus.FORFEITED.value
        deposit.refund_reason = f"Forfeited: {reason}"
        total_amount += remaining
        forfeited_count += 1

    await db.commit()

    logger.info(
        f"Bulk forfeited {forfeited_count} deposits totaling ${total_amount:.2f}",
        extra={"user_id": current_user.id, "deposit_ids": deposit_ids},
    )

    return {"forfeited_count": forfeited_count, "total_amount_forfeited": total_amount}


# Keep extracted route groups at the end to preserve FastAPI match order.
router.include_router(export_router)
router.include_router(deposit_export_router)
router.include_router(report_router)
router.include_router(audit_router)
router.include_router(notification_router)
