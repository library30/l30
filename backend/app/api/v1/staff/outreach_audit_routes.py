# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Staff outreach audit and compliance routes."""

from datetime import date, timedelta

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from ....core.database import get_db
from ....models.outreach import (
    OutreachPartner,
    OutreachVisit,
    BulkCheckout,
    OutreachPartnerStatus,
    VisitStatus,
)
from ....models.user import User
from ..dependencies import require_staff

router = APIRouter()


# =============================================================================
# Audit & Compliance
# =============================================================================


@router.get("/audit/visit-completion-rate")
async def get_visit_completion_audit(
    start_date: date,
    end_date: date,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Audit visit completion rates by staff member."""
    query = (
        select(OutreachVisit)
        .options(selectinload(OutreachVisit.lead_staff))
        .where(OutreachVisit.scheduled_date >= start_date, OutreachVisit.scheduled_date <= end_date)
    )

    result = await db.execute(query)
    visits = result.scalars().all()

    # Group by staff
    staff_stats = {}
    for visit in visits:
        staff_id = visit.lead_staff_id or 0
        staff_name = visit.lead_staff.full_name if visit.lead_staff else "Unassigned"

        if staff_id not in staff_stats:
            staff_stats[staff_id] = {
                "staff_name": staff_name,
                "total": 0,
                "completed": 0,
                "cancelled": 0,
                "no_show": 0,
                "total_attendees": 0,
            }

        staff_stats[staff_id]["total"] += 1

        if visit.status == VisitStatus.COMPLETED.value:
            staff_stats[staff_id]["completed"] += 1
            staff_stats[staff_id]["total_attendees"] += visit.actual_attendees or 0
        elif visit.status == VisitStatus.CANCELLED.value:
            staff_stats[staff_id]["cancelled"] += 1
        elif visit.status == VisitStatus.NO_SHOW.value:
            staff_stats[staff_id]["no_show"] += 1

    # Calculate completion rates
    audit_data = []
    for staff_id, stats in staff_stats.items():
        completion_rate = (stats["completed"] / stats["total"] * 100) if stats["total"] > 0 else 0
        avg_attendance = (
            (stats["total_attendees"] / stats["completed"]) if stats["completed"] > 0 else 0
        )

        audit_data.append(
            {
                "staff_id": staff_id if staff_id != 0 else None,
                "staff_name": stats["staff_name"],
                "total_visits": stats["total"],
                "completed": stats["completed"],
                "cancelled": stats["cancelled"],
                "no_show": stats["no_show"],
                "completion_rate": round(completion_rate, 1),
                "total_attendees": stats["total_attendees"],
                "avg_attendance": round(avg_attendance, 1),
            }
        )

    # Sort by completion rate
    audit_data.sort(key=lambda x: x["completion_rate"], reverse=True)

    return {
        "period": {"start_date": start_date.isoformat(), "end_date": end_date.isoformat()},
        "staff_performance": audit_data,
    }


@router.get("/audit/partner-engagement")
async def get_partner_engagement_audit(
    months: int = Query(default=12, le=36),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Audit partner engagement levels over time."""
    end_date = date.today()
    start_date = end_date - timedelta(days=months * 30)

    # Get all active partners
    partners_query = select(OutreachPartner).where(
        OutreachPartner.status == OutreachPartnerStatus.ACTIVE.value
    )
    partners_result = await db.execute(partners_query)
    partners = partners_result.scalars().all()

    engagement_data = []
    for partner in partners:
        # Count visits
        visits_query = (
            select(func.count())
            .select_from(OutreachVisit)
            .where(
                OutreachVisit.partner_id == partner.id,
                OutreachVisit.scheduled_date >= start_date,
                OutreachVisit.status == VisitStatus.COMPLETED.value,
            )
        )
        visit_count = (await db.execute(visits_query)).scalar() or 0

        # Count bulk checkouts
        checkouts_query = (
            select(func.count())
            .select_from(BulkCheckout)
            .where(BulkCheckout.partner_id == partner.id, BulkCheckout.checkout_date >= start_date)
        )
        checkout_count = (await db.execute(checkouts_query)).scalar() or 0

        # Calculate engagement score
        engagement_score = visit_count * 10 + checkout_count * 5

        last_activity = None
        # Get last visit
        last_visit_query = (
            select(OutreachVisit.scheduled_date)
            .where(
                OutreachVisit.partner_id == partner.id,
                OutreachVisit.status == VisitStatus.COMPLETED.value,
            )
            .order_by(OutreachVisit.scheduled_date.desc())
            .limit(1)
        )
        last_visit = (await db.execute(last_visit_query)).scalar_one_or_none()

        if last_visit:
            last_activity = last_visit

        engagement_data.append(
            {
                "partner_id": partner.id,
                "partner_name": partner.name,
                "partner_type": partner.partner_type,
                "visits_completed": visit_count,
                "bulk_checkouts": checkout_count,
                "engagement_score": engagement_score,
                "last_activity": last_activity.isoformat() if last_activity else None,
                "days_since_activity": (end_date - last_activity).days if last_activity else None,
            }
        )

    # Sort by engagement score
    engagement_data.sort(key=lambda x: x["engagement_score"], reverse=True)

    # Categorize
    high_engagement = [p for p in engagement_data if p["engagement_score"] >= 50]
    medium_engagement = [p for p in engagement_data if 20 <= p["engagement_score"] < 50]
    low_engagement = [p for p in engagement_data if 0 < p["engagement_score"] < 20]
    no_engagement = [p for p in engagement_data if p["engagement_score"] == 0]

    return {
        "period_months": months,
        "total_partners": len(partners),
        "engagement_breakdown": {
            "high": len(high_engagement),
            "medium": len(medium_engagement),
            "low": len(low_engagement),
            "none": len(no_engagement),
        },
        "partners": engagement_data,
    }
