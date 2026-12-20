# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""
State Annual Reports API.

Provides endpoints for generating, retrieving, validating, and exporting
state-required annual reports with pre-populated statistical data.

Features:
- Automatic data aggregation from all library modules
- State-specific data requirements and validation
- Multi-format export (PDF, Excel, XML)
- Year-over-year comparison functionality
- Audit trail and change tracking
"""

from app.core.logging import get_logger
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from ...core.database import get_db
from ...core.rate_limit import limiter
from ...models.user import User
from ...services.annual_report_service import AnnualReportService
from .auth import get_current_user
from .dependencies import check_staff_access

logger = get_logger(__name__)
from .annual_reports_helpers import AnnualReportResponse, ReportListResponse, _status_str
from .annual_reports_entry_routes import router as entry_router
from .annual_reports_reconciliation_routes import router as reconciliation_router
from .annual_reports_export_routes import router as export_router
from .annual_reports_comparison_routes import router as comparison_router

router = APIRouter(prefix="/annual-reports", tags=["annual-reports"])


# ==========================================
# REPORT GENERATION
# ==========================================


@router.post(
    "/generate",
    status_code=status.HTTP_201_CREATED,
    summary="Generate Annual Report",
    description="Generate a comprehensive annual report for a fiscal year with all statistical fields pre-populated.",
    response_model=AnnualReportResponse,
)
@limiter.limit("10/hour")
async def generate_annual_report(
    request: Request,
    fiscal_year: int = Query(..., ge=2000, le=2099, description="Fiscal year (e.g., 2025)"),
    state_code: str = Query(
        ..., min_length=2, max_length=2, description="State code (e.g., CA, TX)"
    ),
    library_name: str = Query(..., min_length=1, description="Library name"),
    library_id: Optional[str] = Query(None, description="Optional state library ID"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> AnnualReportResponse:
    """
    Generate a comprehensive state annual report.

    Aggregates data from all library modules:
    - Circulation statistics (checkouts, renewals, holds)
    - Patron registration and demographics
    - Program attendance and events
    - Collection size and acquisitions
    - Financial figures from budget module
    - Staff FTE calculations
    - Hours open calculations
    - Building square footage
    - Technology counts
    - Visitor statistics and reference questions

    Returns pre-populated report with all statistical fields calculated.
    """
    try:
        check_staff_access(current_user)

        service = AnnualReportService(db)

        # Generate the report
        report = await service.generate_annual_report(
            fiscal_year=fiscal_year,
            state_code=state_code,
            library_name=library_name,
            library_id=library_id,
            user_id=current_user.id,
        )

        logger.info(f"Annual report generated: ID {report.id}, FY{fiscal_year}, {state_code}")

        return {
            "id": report.id,
            "fiscal_year": report.fiscal_year,
            "state_code": report.state_code,
            "library_name": report.library_name,
            "status": _status_str(report.status),
            "is_validated": report.is_validated,
            "total_checkouts": report.total_checkouts,
            "total_registered_patrons": report.total_registered_patrons,
            "total_programs_offered": report.total_programs_offered,
            "generated_at": report.generated_at.isoformat(),
        }

    except Exception as e:
        logger.error(f"Error generating annual report: {str(e)}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to generate annual report",
        ) from e


# ==========================================
# REPORT RETRIEVAL
# ==========================================


@router.get(
    "/{report_id}",
    summary="Get Annual Report",
    description="Retrieve a specific annual report by ID.",
)
@limiter.limit("30/minute")
async def get_annual_report(
    request: Request,
    report_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict:
    """
    Retrieve a specific annual report with all data fields.

    Returns complete report including:
    - All statistical fields
    - Validation status and errors
    - Year-over-year comparisons
    - Export file paths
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
            "id": report.id,
            "fiscal_year": report.fiscal_year,
            "state_code": report.state_code,
            "library_name": report.library_name,
            "library_id": report.library_id,
            "status": _status_str(report.status),
            "is_validated": report.is_validated,
            "validation_errors": report.validation_errors,
            # Circulation
            "total_checkouts": report.total_checkouts,
            "total_renewals": report.total_renewals,
            "total_returns": report.total_returns,
            "checkouts_by_item_type": report.checkouts_by_item_type,
            "total_holds_placed": report.total_holds_placed,
            "total_holds_filled": report.total_holds_filled,
            "collection_turnover_rate": float(report.collection_turnover_rate)
            if report.collection_turnover_rate
            else None,
            # Patron
            "total_registered_patrons": report.total_registered_patrons,
            "active_patrons": report.active_patrons,
            "new_patrons_registered": report.new_patrons_registered,
            "patrons_by_age_group": report.patrons_by_age_group,
            "resident_patrons": report.resident_patrons,
            "non_resident_patrons": report.non_resident_patrons,
            # Collection
            "total_items_owned": report.total_items_owned,
            "total_titles_owned": report.total_titles_owned,
            "items_by_format": report.items_by_format,
            "items_added_during_year": report.items_added_during_year,
            "items_withdrawn_during_year": report.items_withdrawn_during_year,
            "electronic_titles": report.electronic_titles,
            "total_collection_value": float(report.total_collection_value)
            if report.total_collection_value
            else None,
            # Programs
            "total_programs_offered": report.total_programs_offered,
            "total_program_attendance": report.total_program_attendance,
            "avg_attendance_per_program": float(report.avg_attendance_per_program)
            if report.avg_attendance_per_program
            else None,
            # Facility
            "total_hours_open_per_year": report.total_hours_open_per_year,
            "days_open_per_week": report.days_open_per_week,
            "building_square_footage": report.building_square_footage,
            "number_of_locations": report.number_of_locations,
            # Technology
            "public_computer_stations": report.public_computer_stations,
            "wifi_enabled": report.wifi_enabled,
            # Financial
            "total_operating_revenue": float(report.total_operating_revenue)
            if report.total_operating_revenue
            else None,
            "total_operating_expenditure": float(report.total_operating_expenditure)
            if report.total_operating_expenditure
            else None,
            "personnel_expenditure": float(report.personnel_expenditure)
            if report.personnel_expenditure
            else None,
            # Staff
            "total_staff_fte": float(report.total_staff_fte) if report.total_staff_fte else None,
            # Visitor
            "total_library_visits": report.total_library_visits,
            "reference_questions_answered": report.reference_questions_answered,
            # Year-over-year
            "checkout_growth_percent": float(report.checkout_growth_percent)
            if report.checkout_growth_percent
            else None,
            "patron_growth_percent": float(report.patron_growth_percent)
            if report.patron_growth_percent
            else None,
            "visit_growth_percent": float(report.visit_growth_percent)
            if report.visit_growth_percent
            else None,
            # Website traffic (Umami)
            "website_traffic": (report.additional_metrics or {}).get("website_traffic"),
            "generated_at": report.generated_at.isoformat(),
            "last_modified_at": report.last_modified_at.isoformat()
            if report.last_modified_at
            else None,
            "submitted_to_state_at": report.submitted_to_state_at.isoformat()
            if report.submitted_to_state_at
            else None,
            "submission_status": report.submission_status,
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error retrieving annual report: {str(e)}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to retrieve annual report",
        ) from e


# ==========================================
# REPORT LISTING
# ==========================================


@router.get(
    "",
    summary="List Annual Reports",
    description="List annual reports with optional filtering by fiscal year or state code.",
    response_model=ReportListResponse,
)
@limiter.limit("30/minute")
async def list_annual_reports(
    request: Request,
    fiscal_year: Optional[int] = Query(None, description="Filter by fiscal year"),
    state_code: Optional[str] = Query(None, description="Filter by state code"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ReportListResponse:
    """
    List annual reports.

    Optional filters:
    - `fiscal_year`: Filter by fiscal year
    - `state_code`: Filter by state code
    """
    try:
        check_staff_access(current_user)

        service = AnnualReportService(db)
        reports = await service.list_reports(
            fiscal_year=fiscal_year,
            state_code=state_code,
        )

        return {
            "reports": [
                {
                    "id": r.id,
                    "fiscal_year": r.fiscal_year,
                    "state_code": r.state_code,
                    "library_name": r.library_name,
                    "status": _status_str(r.status),
                    "is_validated": r.is_validated,
                    "generated_at": r.generated_at.isoformat(),
                    "submitted_to_state_at": r.submitted_to_state_at.isoformat()
                    if r.submitted_to_state_at
                    else None,
                }
                for r in reports
            ],
            "count": len(reports),
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error listing annual reports: {str(e)}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to list annual reports",
        ) from e


# Keep extracted route groups at the end to preserve FastAPI match order.
router.include_router(entry_router)
router.include_router(reconciliation_router)
router.include_router(export_router)
router.include_router(comparison_router)
