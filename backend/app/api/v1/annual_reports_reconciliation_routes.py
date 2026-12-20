# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Annual report reconciliation routes."""

from app.core.logging import get_logger
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from ...core.database import get_db
from ...core.rate_limit import limiter
from ...models.annual_report import AnnualReport
from ...models.user import User
from ...services.annual_report_service import AnnualReportService
from .auth import get_current_user
from .dependencies import check_staff_access

logger = get_logger(__name__)

router = APIRouter()


# ==========================================
# RECONCILIATION
# ==========================================

# Stored report column -> (live source method key, field within that source dict).
_RECONCILIATION_FIELDS = [
    ("total_checkouts", "circulation", "total_checkouts"),
    ("total_renewals", "circulation", "total_renewals"),
    ("total_circulation", "circulation", "total_circulation"),
    ("total_program_attendance", "program", "total_program_attendance"),
    ("total_library_visits", "visits", "total_library_visits"),
    ("reference_questions_answered", "visits", "reference_questions_answered"),
]


@router.get(
    "/{report_id}/reconciliation",
    summary="Reconcile Annual Report",
    description="Re-run each reconcilable field's source query live over the report's "
    "fiscal year and report drift between the stored snapshot and the current value.",
)
@limiter.limit("30/minute")
async def reconcile_annual_report(
    request: Request,
    report_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Diff stored report values against freshly-computed live source values."""
    try:
        check_staff_access(current_user)

        report = await db.get(AnnualReport, report_id)
        if report is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Annual report not found",
            )

        fiscal_year = report.fiscal_year
        fiscal_start = date(fiscal_year - 1, 7, 1)
        fiscal_end = date(fiscal_year, 6, 30)
        today = date.today()
        if fiscal_end > today:
            fiscal_end = today

        # Snapshot stored values up front; the per-section rollbacks below expire
        # the ORM object.
        stored = {field: getattr(report, field) for field, _, _ in _RECONCILIATION_FIELDS}

        service = AnnualReportService(db)
        # Each source method is read-only and self-contained. Roll back after each so
        # an aborted section (e.g. a section that errors on its own data) cannot poison
        # the next section's query.
        sources: dict = {}
        sources["circulation"] = await service._get_circulation_data(fiscal_start, fiscal_end)
        await db.rollback()
        sources["program"] = await service._get_program_data(fiscal_start, fiscal_end)
        await db.rollback()
        sources["visits"] = await service._get_visitor_data(fiscal_start, fiscal_end)
        await db.rollback()

        fields = []
        for field, source, key in _RECONCILIATION_FIELDS:
            report_value = stored.get(field)
            live_value = (sources.get(source) or {}).get(key)
            drift = None
            if live_value is not None:
                drift = live_value - (report_value or 0)
            fields.append(
                {
                    "field": field,
                    "report_value": report_value,
                    "live_source_value": live_value,
                    "drift": drift,
                }
            )

        return {"report_id": report_id, "fields": fields}

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error reconciling annual report: {str(e)}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to reconcile annual report",
        ) from e
