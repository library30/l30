# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Book drop check-in exception and statistics routes."""

from app.core.logging import get_logger
from datetime import date
from decimal import Decimal
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from ...core.database import get_db
from ...models.book_drop import (
    ExceptionType,
)
from ...models.user import User
from ...schemas.book_drop import (
    CheckInExceptionResponse,
    ResolveExceptionRequest,
    CheckInStatisticResponse,
    StatisticsSummary,
)
from ...services.book_drop_service import BookDropService
from ...services.batch_checkin_service import BatchCheckInService
from .dependencies import require_staff

logger = get_logger(__name__)

router = APIRouter()


# =============================================================================
# Exceptions
# =============================================================================


@router.get("/exceptions", response_model=list[CheckInExceptionResponse])
async def list_exceptions(
    branch_location: Optional[str] = Query(None),
    exception_type: Optional[ExceptionType] = Query(None),
    resolved: bool = Query(False, description="Include resolved exceptions"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    staff_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """List check-in exceptions requiring attention."""
    batch_service = BatchCheckInService(db)
    exceptions, total = await batch_service.get_pending_exceptions(
        branch_location=branch_location, exception_type=exception_type, limit=limit, offset=offset
    )
    return exceptions


@router.post("/exceptions/{exception_id}/resolve", response_model=CheckInExceptionResponse)
async def resolve_exception(
    exception_id: int,
    data: ResolveExceptionRequest,
    staff_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """Resolve a check-in exception."""
    batch_service = BatchCheckInService(db)

    try:
        exception = await batch_service.resolve_exception(
            exception_id=exception_id, staff=staff_user, action_taken=data.action_taken
        )
        return exception

    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e)) from e
    except Exception as e:
        logger.error(f"Failed to resolve exception: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Failed to resolve exception"
        ) from e


# =============================================================================
# Statistics
# =============================================================================


@router.get("/statistics", response_model=list[CheckInStatisticResponse])
async def get_statistics(
    start_date: date = Query(...),
    end_date: date = Query(...),
    branch_location: Optional[str] = Query(None),
    book_drop_id: Optional[int] = Query(None),
    staff_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """Get check-in statistics for a date range."""
    service = BookDropService(db)
    stats = await service.get_statistics(
        start_date=start_date,
        end_date=end_date,
        branch_location=branch_location,
        book_drop_id=book_drop_id,
    )
    return stats


@router.get("/statistics/summary", response_model=StatisticsSummary)
async def get_statistics_summary(
    start_date: date = Query(...),
    end_date: date = Query(...),
    branch_location: Optional[str] = Query(None),
    staff_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """Get summary statistics for a date range."""
    service = BookDropService(db)
    summary = await service.get_statistics_summary(
        start_date=start_date, end_date=end_date, branch_location=branch_location
    )

    return StatisticsSummary(
        period_start=summary["period_start"],
        period_end=summary["period_end"],
        branch_location=summary.get("branch_location"),
        total_checkins=summary["total_checkins"],
        avg_daily_checkins=summary.get("avg_daily_checkins", 0),
        peak_hour=summary.get("peak_hour", 0),
        peak_day_of_week=summary.get("peak_day_of_week", 0),
        holds_trapped_total=summary.get("holds_trapped_total", 0),
        transits_total=summary.get("transits_total", 0),
        exceptions_total=summary.get("exceptions_total", 0),
        total_fines=Decimal(str(summary.get("total_fines", 0))),
        total_fines_waived=Decimal(str(summary.get("total_fines_waived", 0))),
        staff_checkins_pct=summary.get("staff_checkins_pct", 0),
        book_drop_checkins_pct=summary.get("book_drop_checkins_pct", 0),
        self_service_checkins_pct=summary.get("self_service_checkins_pct", 0),
    )
