# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Annual report routes: validation, director finance and e-circulation entry, certification."""

from app.core.logging import get_logger
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from ...core.database import get_db
from ...core.rate_limit import limiter
from ...models.annual_report import AnnualReport, ReportStatus
from ...models.user import User
from ...schemas.annual_report_finance import FinanceEntry, FinanceEntryResponse
from ...schemas.annual_report_ecirc import (
    ElectronicCirculationEntry,
    ElectronicCirculationResponse,
)
from ...services.annual_report_service import AnnualReportService
from ...services.annual_report_validation import sums_match, validate
from .auth import get_current_user
from .dependencies import check_staff_access
from .annual_reports_helpers import _money, _status_str

logger = get_logger(__name__)

router = APIRouter()


# ==========================================
# VALIDATION
# ==========================================


@router.post(
    "/{report_id}/validate",
    summary="Validate Annual Report",
    description="Validate an annual report against state-specific data requirements.",
)
@limiter.limit("30/minute")
async def validate_annual_report(
    request: Request,
    report_id: int,
    state_code: Optional[str] = Query(None, description="Override state code for validation"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Validate an annual report.

    Checks all required fields against state-specific validation rules.
    Returns validation status and any errors.
    """
    try:
        check_staff_access(current_user)

        service = AnnualReportService(db)
        is_valid, errors = await service.validate_report(report_id, state_code)

        return {
            "report_id": report_id,
            "is_valid": is_valid,
            "errors": errors,
            "error_count": len(errors),
        }

    except Exception as e:
        logger.error(f"Error validating annual report: {str(e)}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to validate annual report",
        ) from e


# ==========================================
# DIRECTOR FINANCE ENTRY
# ==========================================


@router.patch(
    "/{report_id}/finance",
    summary="Enter Director Finance",
    description="Manually enter PLS finance (operating revenue/expenditure + capital). "
    "Lines must reconcile to their totals; tags the report's finance as director-entered.",
    response_model=FinanceEntryResponse,
)
@limiter.limit("30/minute")
async def enter_annual_report_finance(
    request: Request,
    report_id: int,
    payload: FinanceEntry,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> FinanceEntryResponse:
    """Persist director-entered finance, tagging the financial data source manual."""
    try:
        check_staff_access(current_user)

        report = await db.get(AnnualReport, report_id)
        if report is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Annual report not found",
            )

        rev = payload.revenue
        exp = payload.expenditure

        # Lines must reconcile to their totals (same arithmetic the validator uses).
        if not sums_match(
            payload.total_operating_revenue,
            [rev.local, rev.state, rev.federal, rev.other],
        ):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Revenue lines do not sum to total operating revenue.",
            )
        if not sums_match(
            payload.total_operating_expenditure,
            [exp.salaries, exp.benefits, exp.print, exp.electronic, exp.other],
        ):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Expenditure lines do not sum to total operating expenditure.",
            )

        # Capital revenue lines (when supplied) must reconcile to capital outlay.
        if payload.capital_revenue is not None:
            cap = payload.capital_revenue
            if not sums_match(
                payload.capital_outlay,
                [cap.local, cap.state, cap.federal, cap.other],
            ):
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="Capital revenue lines do not sum to capital outlay.",
                )

        # JSONB columns hold display breakdowns; the Numeric columns are authoritative.
        # Quantize each breakdown value to cents so large budgets don't float-drift
        # pennies; kept as JSON numbers (exporters/frontend read them as numbers).
        report.total_operating_revenue = payload.total_operating_revenue
        report.revenue_by_source = {
            "local": _money(rev.local),
            "state": _money(rev.state),
            "federal": _money(rev.federal),
            "other": _money(rev.other),
        }
        report.total_operating_expenditure = payload.total_operating_expenditure
        report.expenditure_by_category = {
            "salaries": _money(exp.salaries),
            "benefits": _money(exp.benefits),
            "print": _money(exp.print),
            "electronic": _money(exp.electronic),
            "other": _money(exp.other),
        }
        # Roll the PLS lines into the columns the report/exports already display.
        report.personnel_expenditure = exp.salaries + exp.benefits
        report.collection_expenditure = exp.print + exp.electronic
        report.other_expenditure = exp.other

        report.capital_outlay = payload.capital_outlay
        if payload.capital_revenue is not None:
            cap = payload.capital_revenue
            report.capital_revenue = {
                "local": _money(cap.local),
                "state": _money(cap.state),
                "federal": _money(cap.federal),
                "other": _money(cap.other),
            }

        # First-class, audited provenance columns (the PLS completeness gate).
        report.finance_source = "manual"
        report.finance_entered_at = datetime.now(timezone.utc)
        report.finance_entered_by_id = current_user.id

        # Keep the legacy JSONB tag for display back-compat (reassign so
        # SQLAlchemy tracks the JSONB change).
        data_sources = dict(report.data_sources or {})
        data_sources["financial"] = "manual"
        report.data_sources = data_sources

        report.last_modified_by_id = current_user.id

        await db.flush()
        logger.info(f"Finance entered for annual report {report_id} by user {current_user.id}")

        return FinanceEntryResponse(
            report_id=report.id,
            total_operating_revenue=report.total_operating_revenue,
            total_operating_expenditure=report.total_operating_expenditure,
            capital_outlay=report.capital_outlay,
            data_source="manual",
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error entering finance for annual report: {str(e)}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to enter annual report finance",
        ) from e


@router.patch(
    "/{report_id}/electronic-circulation",
    summary="Enter Third-Party Electronic Circulation",
    description="Manually enter third-party e-platform circulation (OverDrive/Libby, "
    "Hoopla, e-audio, ...) per platform. The total is folded into the PLS-reported "
    "electronic_circulation and total_circulation. Idempotent: repeated calls replace "
    "rather than accumulate.",
    response_model=ElectronicCirculationResponse,
)
@limiter.limit("30/minute")
async def enter_annual_report_electronic_circulation(
    request: Request,
    report_id: int,
    payload: ElectronicCirculationEntry,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ElectronicCirculationResponse:
    """Persist third-party e-circ and fold it into the PLS electronic/total figures."""
    try:
        check_staff_access(current_user)

        report = await db.get(AnnualReport, report_id)
        if report is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Annual report not found",
            )

        by_platform = dict(payload.by_platform)
        new_tp = sum(by_platform.values())

        # Recover the native (non-third-party) figures by subtracting the prior
        # third-party amount, so repeated PATCHes replace rather than accumulate.
        prior_tp = report.third_party_electronic_circulation or 0
        native_electronic = (report.electronic_circulation or 0) - prior_tp
        native_total = (report.total_circulation or 0) - prior_tp

        report.third_party_electronic_circulation = new_tp
        report.electronic_circulation_by_platform = by_platform
        # PLS electronic = native ebook checkouts + third-party platform circulation.
        report.electronic_circulation = native_electronic + new_tp
        # Total circulation includes the third-party amount. Physical is untouched —
        # third-party circulation is electronic, not physical.
        report.total_circulation = native_total + new_tp

        report.last_modified_by_id = current_user.id

        await db.flush()
        logger.info(
            f"Third-party e-circ entered for annual report {report_id} by user {current_user.id}"
        )

        return ElectronicCirculationResponse(
            report_id=report.id,
            third_party_electronic_circulation=report.third_party_electronic_circulation,
            electronic_circulation_by_platform=by_platform,
            electronic_circulation=report.electronic_circulation,
            total_circulation=report.total_circulation,
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(
            f"Error entering electronic circulation for annual report: {str(e)}",
            exc_info=True,
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to enter annual report electronic circulation",
        ) from e


# ==========================================
# CERTIFICATION
# ==========================================


@router.post(
    "/{report_id}/certify",
    summary="Certify Annual Report",
    description="Certify a report for submission. Blocked (409) while PLS validation "
    "errors remain; on success transitions status to validated and records the certifier.",
)
@limiter.limit("30/minute")
async def certify_annual_report(
    request: Request,
    report_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Gate submission on PLS validation; certify and stamp the certifier when clean."""
    try:
        check_staff_access(current_user)

        report = await db.get(AnnualReport, report_id)
        if report is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Annual report not found",
            )

        errors = validate(report)
        if errors:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "message": "Report cannot be certified until validation passes.",
                    "error_count": len(errors),
                    "errors": [e.to_dict() for e in errors],
                },
            )

        report.is_validated = True
        report.validation_errors = None
        report.validated_by_id = current_user.id
        report.validated_at = datetime.now(timezone.utc)
        report.status = ReportStatus.VALIDATED

        await db.flush()
        logger.info(f"Annual report {report_id} certified by user {current_user.id}")

        return {
            "report_id": report.id,
            "status": _status_str(report.status),
            "is_validated": True,
            "validated_by_id": report.validated_by_id,
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error certifying annual report: {str(e)}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to certify annual report",
        ) from e
