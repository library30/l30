# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Annual report year-over-year comparison routes."""

from app.core.logging import get_logger

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from ...core.database import get_db
from ...core.rate_limit import limiter
from ...models.user import User
from ...services.annual_report_service import AnnualReportService
from .auth import get_current_user
from .dependencies import check_staff_access

logger = get_logger(__name__)

router = APIRouter()


# ==========================================
# COMPARISON
# ==========================================


@router.get(
    "/{report_id}/comparison",
    summary="Year-over-Year Comparison",
    description="Get year-over-year comparison data for an annual report.",
)
@limiter.limit("30/minute")
async def get_yoy_comparison(
    request: Request,
    report_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Get year-over-year comparison metrics.

    Shows growth percentages and changes in key metrics compared to prior year.
    """
    try:
        check_staff_access(current_user)

        service = AnnualReportService(db)
        report = await service.get_report(report_id)

        if not report:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Annual report not found",
            )

        return {
            "report_id": report_id,
            "current_year": {
                "total_checkouts": report.total_checkouts,
                "total_patrons": report.total_registered_patrons,
                "total_visits": report.total_library_visits,
                "total_programs": report.total_programs_offered,
                "total_expenditure": float(report.total_operating_expenditure)
                if report.total_operating_expenditure
                else None,
            },
            "prior_year": {
                "total_checkouts": report.prior_year_total_checkouts,
                "total_patrons": report.prior_year_total_patrons,
                "total_visits": report.prior_year_total_visits,
                "total_programs": report.prior_year_total_programs,
                "total_expenditure": float(report.prior_year_total_expenditure)
                if report.prior_year_total_expenditure
                else None,
            },
            "growth_percent": {
                "checkouts": float(report.checkout_growth_percent)
                if report.checkout_growth_percent
                else None,
                "patrons": float(report.patron_growth_percent)
                if report.patron_growth_percent
                else None,
                "visits": float(report.visit_growth_percent)
                if report.visit_growth_percent
                else None,
                "programs": float(report.program_growth_percent)
                if report.program_growth_percent
                else None,
            },
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error getting year-over-year comparison: {str(e)}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to get year-over-year comparison",
        ) from e
