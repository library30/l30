# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Staff outreach CSV exports: partners, visits, bulk checkouts."""

import csv
import io
from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from ....core.database import get_db
from ....core.logging import get_logger
from ....models.outreach import (
    OutreachPartner,
    OutreachVisit,
    BulkCheckout,
    OutreachPartnerStatus,
    VisitStatus,
    BulkCheckoutStatus,
)
from ....models.user import User
from ..dependencies import require_staff

logger = get_logger(__name__)

router = APIRouter()


# =============================================================================
# Export Endpoints
# =============================================================================


@router.get("/export/partners")
async def export_partners_csv(
    status: Optional[OutreachPartnerStatus] = None,
    partner_type: Optional[str] = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Export partners to CSV format."""
    query = select(OutreachPartner)

    if status:
        query = query.where(OutreachPartner.status == status.value)
    if partner_type:
        query = query.where(OutreachPartner.partner_type == partner_type)

    query = query.order_by(OutreachPartner.name)
    result = await db.execute(query)
    partners = result.scalars().all()

    # Create CSV
    output = io.StringIO()
    writer = csv.writer(output)

    # Header
    writer.writerow(
        [
            "ID",
            "Name",
            "Type",
            "Status",
            "Address",
            "City",
            "State",
            "Zip",
            "Primary Contact",
            "Contact Email",
            "Contact Phone",
            "School Level",
            "School District",
            "Student Count",
            "Teacher Count",
            "Partnership Start",
            "Partnership End",
            "Allows Bulk Checkout",
            "Allows Institutional Card",
            "Requires Deposit",
            "Default Deposit",
            "Checkout Limit",
            "Loan Period Days",
            "Created At",
        ]
    )

    # Data rows
    for p in partners:
        writer.writerow(
            [
                p.id,
                p.name,
                p.partner_type,
                p.status,
                p.address_line1,
                p.city,
                p.state,
                p.zip_code,
                p.primary_contact_name,
                p.primary_contact_email,
                p.primary_contact_phone,
                p.school_level,
                p.school_district,
                p.student_count,
                p.teacher_count,
                p.partnership_start_date,
                p.partnership_end_date,
                p.allows_bulk_checkout,
                p.allows_institutional_card,
                p.requires_deposit,
                p.default_deposit_amount,
                p.checkout_limit,
                p.loan_period_days,
                getattr(p, "created_at", None).isoformat()
                if getattr(p, "created_at", None)
                else "",
            ]
        )

    output.seek(0)

    logger.info(f"Exported {len(partners)} partners to CSV", extra={"user_id": current_user.id})

    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv",
        headers={
            "Content-Disposition": f"attachment; filename=outreach_partners_{date.today()}.csv"
        },
    )


@router.get("/export/visits")
async def export_visits_csv(
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
    status: Optional[VisitStatus] = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Export visits to CSV format."""
    query = select(OutreachVisit).options(
        selectinload(OutreachVisit.partner), selectinload(OutreachVisit.lead_staff)
    )

    if start_date:
        query = query.where(OutreachVisit.scheduled_date >= start_date)
    if end_date:
        query = query.where(OutreachVisit.scheduled_date <= end_date)
    if status:
        query = query.where(OutreachVisit.status == status.value)

    query = query.order_by(OutreachVisit.scheduled_date.desc())
    result = await db.execute(query)
    visits = result.scalars().all()

    output = io.StringIO()
    writer = csv.writer(output)

    writer.writerow(
        [
            "ID",
            "Partner",
            "Visit Type",
            "Status",
            "Title",
            "Scheduled Date",
            "Start Time",
            "End Time",
            "Location",
            "Room",
            "Expected Attendees",
            "Actual Attendees",
            "Age Group",
            "Lead Staff",
            "Items Delivered",
            "Items Picked Up",
            "New Cards Issued",
            "Books Checked Out",
            "Partner Rating",
            "Follow Up Needed",
            "Created At",
        ]
    )

    for v in visits:
        writer.writerow(
            [
                v.id,
                v.partner.name if v.partner else "",
                v.visit_type,
                v.status,
                v.title,
                v.scheduled_date,
                v.scheduled_start_time,
                v.scheduled_end_time,
                v.location_name,
                v.location_room,
                v.expected_attendees,
                v.actual_attendees,
                v.age_group,
                v.lead_staff.full_name if v.lead_staff else "",
                v.items_delivered,
                v.items_picked_up,
                v.new_cards_issued,
                v.books_checked_out,
                v.partner_rating,
                v.follow_up_needed,
                getattr(v, "created_at", None).isoformat()
                if getattr(v, "created_at", None)
                else "",
            ]
        )

    output.seek(0)

    logger.info(f"Exported {len(visits)} visits to CSV", extra={"user_id": current_user.id})

    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename=outreach_visits_{date.today()}.csv"},
    )


@router.get("/export/bulk-checkouts")
async def export_bulk_checkouts_csv(
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
    status: Optional[BulkCheckoutStatus] = None,
    include_items: bool = False,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Export bulk checkouts to CSV format."""
    query = select(BulkCheckout).options(
        selectinload(BulkCheckout.partner),
        selectinload(BulkCheckout.items) if include_items else selectinload(BulkCheckout.partner),
    )

    if start_date:
        query = query.where(BulkCheckout.checkout_date >= start_date)
    if end_date:
        query = query.where(BulkCheckout.checkout_date <= end_date)
    if status:
        query = query.where(BulkCheckout.status == status.value)

    query = query.order_by(BulkCheckout.checkout_date.desc())
    result = await db.execute(query)
    checkouts = result.scalars().all()

    output = io.StringIO()
    writer = csv.writer(output)

    if include_items:
        writer.writerow(
            [
                "Checkout ID",
                "Partner",
                "Checkout Name",
                "Status",
                "Requestor",
                "Classroom",
                "Grade Level",
                "Checkout Date",
                "Due Date",
                "Returned Date",
                "Item Barcode",
                "Item Title",
                "Item Status",
                "Item Returned At",
            ]
        )

        for c in checkouts:
            for item in c.items:
                writer.writerow(
                    [
                        c.id,
                        c.partner.name if c.partner else "",
                        c.checkout_name,
                        c.status,
                        c.requestor_name,
                        c.classroom_name,
                        c.grade_level,
                        c.checkout_date,
                        c.due_date,
                        c.returned_date,
                        item.barcode,
                        item.title,
                        item.status,
                        item.returned_at.isoformat() if item.returned_at else "",
                    ]
                )
    else:
        writer.writerow(
            [
                "ID",
                "Partner",
                "Checkout Name",
                "Status",
                "Requestor",
                "Email",
                "Phone",
                "Classroom",
                "Grade Level",
                "Checkout Date",
                "Due Date",
                "Returned Date",
                "Total Items",
                "Returned",
                "Lost",
                "Damaged",
                "Deposit Required",
                "Deposit Amount",
                "Deposit Collected",
                "Created At",
            ]
        )

        for c in checkouts:
            writer.writerow(
                [
                    c.id,
                    c.partner.name if c.partner else "",
                    c.checkout_name,
                    c.status,
                    c.requestor_name,
                    c.requestor_email,
                    c.requestor_phone,
                    c.classroom_name,
                    c.grade_level,
                    c.checkout_date,
                    c.due_date,
                    c.returned_date,
                    c.total_items,
                    c.items_returned,
                    c.items_lost,
                    c.items_damaged,
                    c.deposit_required,
                    c.deposit_amount,
                    c.deposit_collected,
                    getattr(c, "created_at", None).isoformat()
                    if getattr(c, "created_at", None)
                    else "",
                ]
            )

    output.seek(0)

    logger.info(
        f"Exported {len(checkouts)} bulk checkouts to CSV", extra={"user_id": current_user.id}
    )

    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename=bulk_checkouts_{date.today()}.csv"},
    )
