# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Staff patron routes: stolen card, fraud alerts, onboarding status."""

from fastapi import APIRouter, Depends, Request, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ....core.database import get_db
from ....core.shortcuts import get_or_404
from ....core.rate_limit import limiter
from ....models.user import (
    User,
)
from ..dependencies import require_staff


router = APIRouter()


# =============================================================================
# STOLEN CARD WORKFLOW (Exploit #2 countermeasure)
# =============================================================================


class StolenCardReport(BaseModel):
    notes: str = ""
    issue_replacement: bool = True


@router.post("/{patron_id}/report-stolen-card", status_code=status.HTTP_200_OK)
@limiter.limit("10/minute")
async def report_stolen_card(
    request: Request,
    patron_id: int,
    report: StolenCardReport,
    staff_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """Report a patron's library card as stolen.

    Deactivates the current card, issues a replacement, and flags recent
    charges for staff review. Creates a full audit trail with timestamps
    so charges can be categorized as pre/post the stolen card report.
    """
    from ....services.fraud_detection_service import report_card_stolen

    result = await report_card_stolen(
        patron_id=patron_id,
        db=db,
        staff_id=staff_user.id,
        notes=report.notes,
        issue_replacement=report.issue_replacement,
    )
    await db.commit()

    return {
        "message": "Card reported stolen. Review flagged charges below.",
        "patron_id": result["patron_id"],
        "old_card": result["old_card"],
        "new_card": result["new_card"],
        "report_timestamp": result["report_timestamp"].isoformat(),
        "flagged_checkouts": result["flagged_checkouts"],
        "flagged_fines": result["flagged_fines"],
    }


# =============================================================================
# FRAUD DETECTION ALERTS (Exploits #6, #1 countermeasures)
# =============================================================================


@router.get("/{patron_id}/fraud-alerts", status_code=status.HTTP_200_OK)
async def get_patron_fraud_alerts(
    patron_id: int,
    staff_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """Get all fraud detection alerts for a patron.

    Returns waiver-frequency alerts, claims-returned escalations,
    stolen card reports, and bounced check records.
    """
    from ....models.audit_log import AuditAction, AuditLog

    result = await db.execute(
        select(AuditLog)
        .where(
            AuditLog.target_user_id == patron_id,
            AuditLog.action.in_(
                [
                    AuditAction.WAIVER_FREQUENCY_ALERT,
                    AuditAction.CLAIMS_RETURNED_ESCALATION,
                    AuditAction.CARD_REPORTED_STOLEN,
                    AuditAction.CHECK_BOUNCED,
                ]
            ),
        )
        .order_by(AuditLog.created_at.desc())
    )
    alerts = result.scalars().all()

    return {
        "patron_id": patron_id,
        "alerts": [
            {
                "id": alert.id,
                "type": str(alert.action),
                "details": alert.details,
                "created_at": alert.created_at.isoformat() if alert.created_at else None,
                "staff_id": alert.admin_id,
            }
            for alert in alerts
        ],
        "total": len(alerts),
    }


# =============================================================================
# PATRON ONBOARDING STATUS (Staff view)
# =============================================================================


@router.get("/{patron_id}/onboarding-status", status_code=status.HTTP_200_OK)
async def get_patron_onboarding_status(
    patron_id: int,
    staff_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """Get onboarding status for a patron (staff only)."""
    from ....models.patron_onboarding import PatronOnboardingProgress

    patron = await get_or_404(db, User, patron_id, "Patron not found")

    result = await db.execute(
        select(PatronOnboardingProgress).where(PatronOnboardingProgress.patron_id == patron_id)
    )
    progress = result.scalar_one_or_none()

    if not progress:
        return {
            "patron_id": patron_id,
            "status": "not_started",
            "current_step": 0,
            "total_steps": 5,
            "steps": {},
            "skipped": False,
            "completed_at": None,
            "started_at": None,
            "onboarding_completed_at": patron.onboarding_completed_at.isoformat()
            if patron.onboarding_completed_at
            else None,
            "onboarding_skipped": patron.onboarding_skipped,
        }

    steps = {
        "welcome": progress.step_welcome_completed,
        "preferences": progress.step_preferences_completed,
        "branch": progress.step_branch_completed,
        "tour": progress.step_tour_completed,
        "complete": progress.step_complete_completed,
    }

    if progress.completed_at:
        status_label = "completed"
    elif progress.skipped:
        status_label = "skipped"
    else:
        status_label = "in_progress"

    return {
        "patron_id": patron_id,
        "status": status_label,
        "current_step": progress.current_step,
        "total_steps": 5,
        "steps": steps,
        "skipped": progress.skipped,
        "completed_at": progress.completed_at.isoformat() if progress.completed_at else None,
        "started_at": progress.started_at.isoformat() if progress.started_at else None,
        "onboarding_completed_at": patron.onboarding_completed_at.isoformat()
        if patron.onboarding_completed_at
        else None,
        "onboarding_skipped": patron.onboarding_skipped,
    }


@router.post("/{patron_id}/onboarding/reset", status_code=status.HTTP_200_OK)
async def reset_patron_onboarding(
    patron_id: int,
    staff_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """Reset onboarding for a patron so they can redo the setup wizard (staff only)."""
    from ....models.patron_onboarding import PatronOnboardingProgress

    patron = await get_or_404(db, User, patron_id, "Patron not found")

    result = await db.execute(
        select(PatronOnboardingProgress).where(PatronOnboardingProgress.patron_id == patron_id)
    )
    progress = result.scalar_one_or_none()

    if progress:
        progress.step_welcome_completed = False
        progress.step_preferences_completed = False
        progress.step_branch_completed = False
        progress.step_tour_completed = False
        progress.step_complete_completed = False
        progress.current_step = 1
        progress.skipped = False
        progress.skipped_at = None
        progress.completed_at = None

    patron.onboarding_completed_at = None
    patron.onboarding_skipped = False

    await db.flush()
    return {"status": "ok", "message": "Onboarding reset for patron"}
