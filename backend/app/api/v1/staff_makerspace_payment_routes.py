# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Staff makerspace payment and report routes."""

from app.core.logging import get_logger
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from ...core.database import get_db
from ...core.shortcuts import get_or_404
from ...core.rate_limit import limiter
from ...models.user import User
from ...schemas.makerspace import (
    PaymentCreate,
    PaymentResponse,
    PaymentRefund,
    StaffRevenueReportResponse,
    StaffIncidentSummaryReportResponse,
)
from ...services.makerspace_service import (
    MakerspacePaymentService,
    MakerspaceReportsService,
)
from .dependencies import require_staff

logger = get_logger(__name__)

router = APIRouter()


# =============================================================================
# Payments
# =============================================================================


@router.post("/payments", response_model=PaymentResponse, status_code=status.HTTP_201_CREATED)
@limiter.limit("30/minute")
async def create_payment(
    request: Request,
    payment_data: PaymentCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Record a payment."""
    payment = await MakerspacePaymentService.create_payment(
        db,
        user_id=payment_data.user_id,
        amount=payment_data.amount,
        payment_method=payment_data.payment_method,
        processed_by_id=current_user.id,
        reservation_id=payment_data.reservation_id,
        job_id=payment_data.job_id,
        notes=payment_data.notes,
    )
    logger.info(f"Payment {payment.receipt_number} recorded by user {current_user.id}")
    return PaymentResponse.model_validate(payment)


@router.post("/payments/{payment_id}/refund", response_model=PaymentResponse)
@limiter.limit("10/minute")
async def refund_payment(
    request: Request,
    payment_id: int,
    refund_data: PaymentRefund,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Process a refund."""
    from ...models.makerspace import MakerspacePayment

    payment = await get_or_404(db, MakerspacePayment, payment_id, "Payment not found")

    try:
        payment = await MakerspacePaymentService.refund(
            db, payment, refund_data.amount, refund_data.reason, current_user.id
        )
        logger.info(
            f"Refund of ${refund_data.amount} for payment {payment_id} by user {current_user.id}"
        )
        return PaymentResponse.model_validate(payment)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)) from e


# =============================================================================
# Reports
# =============================================================================


@router.get("/reports/utilization", response_model=list[dict])
@limiter.limit("30/minute")
async def get_utilization_report(
    request: Request,
    start_date: date = Query(...),
    end_date: date = Query(...),
    resource_id: int | None = Query(None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Get resource utilization report."""
    return await MakerspaceReportsService.get_resource_utilization(
        db, start_date, end_date, resource_id
    )


@router.get("/reports/revenue", response_model=StaffRevenueReportResponse)
@limiter.limit("30/minute")
async def get_revenue_report(
    request: Request,
    start_date: date = Query(...),
    end_date: date = Query(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
) -> StaffRevenueReportResponse:
    """Get revenue report."""
    report_data = await MakerspaceReportsService.get_revenue_report(db, start_date, end_date)
    return StaffRevenueReportResponse(**report_data)


@router.get("/reports/popular-equipment", response_model=list[dict])
@limiter.limit("30/minute")
async def get_popular_equipment_report(
    request: Request,
    start_date: date = Query(...),
    end_date: date = Query(...),
    limit: int = Query(10, ge=1, le=50),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Get popular equipment report."""
    return await MakerspaceReportsService.get_popular_equipment(db, start_date, end_date, limit)


@router.get("/reports/incidents", response_model=StaffIncidentSummaryReportResponse)
@limiter.limit("30/minute")
async def get_incident_report(
    request: Request,
    start_date: date = Query(...),
    end_date: date = Query(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
) -> StaffIncidentSummaryReportResponse:
    """Get incident summary report."""
    report_data = await MakerspaceReportsService.get_incident_summary(db, start_date, end_date)
    return StaffIncidentSummaryReportResponse(**report_data)
