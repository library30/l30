# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Staff outreach CSV exports: deposits and institutional cards."""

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
    OutreachDeposit,
    InstitutionalCard,
    DepositStatus,
    InstitutionalCardStatus,
)
from ....models.user import User
from ..dependencies import require_staff

logger = get_logger(__name__)

router = APIRouter()


@router.get("/export/deposits")
async def export_deposits_csv(
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
    status: Optional[DepositStatus] = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Export deposits to CSV format."""
    query = select(OutreachDeposit).options(
        selectinload(OutreachDeposit.partner),
        selectinload(OutreachDeposit.collected_by),
        selectinload(OutreachDeposit.refunded_by),
    )

    if start_date:
        query = query.where(OutreachDeposit.collected_date >= start_date)
    if end_date:
        query = query.where(OutreachDeposit.collected_date <= end_date)
    if status:
        query = query.where(OutreachDeposit.status == status.value)

    query = query.order_by(OutreachDeposit.collected_date.desc())
    result = await db.execute(query)
    deposits = result.scalars().all()

    output = io.StringIO()
    writer = csv.writer(output)

    writer.writerow(
        [
            "ID",
            "Partner",
            "Deposit Type",
            "Status",
            "Amount",
            "Amount Applied",
            "Amount Refunded",
            "Balance",
            "Payment Method",
            "Payment Reference",
            "Receipt Number",
            "Collected Date",
            "Refund Date",
            "Expiry Date",
            "Collected By",
            "Refunded By",
            "Notes",
            "Refund Reason",
        ]
    )

    for d in deposits:
        balance = d.amount - d.amount_applied - d.amount_refunded
        writer.writerow(
            [
                d.id,
                d.partner.name if d.partner else "",
                d.deposit_type,
                d.status,
                d.amount,
                d.amount_applied,
                d.amount_refunded,
                balance,
                d.payment_method,
                d.payment_reference,
                d.receipt_number,
                d.collected_date,
                d.refund_date,
                d.expiry_date,
                d.collected_by.full_name if d.collected_by else "",
                d.refunded_by.full_name if d.refunded_by else "",
                d.notes,
                d.refund_reason,
            ]
        )

    output.seek(0)

    logger.info(f"Exported {len(deposits)} deposits to CSV", extra={"user_id": current_user.id})

    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv",
        headers={
            "Content-Disposition": f"attachment; filename=outreach_deposits_{date.today()}.csv"
        },
    )


@router.get("/export/institutional-cards")
async def export_institutional_cards_csv(
    status: Optional[InstitutionalCardStatus] = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Export institutional cards to CSV format."""
    query = select(InstitutionalCard).options(
        selectinload(InstitutionalCard.partner), selectinload(InstitutionalCard.issued_by)
    )

    if status:
        query = query.where(InstitutionalCard.status == status.value)

    query = query.order_by(InstitutionalCard.card_name)
    result = await db.execute(query)
    cards = result.scalars().all()

    output = io.StringIO()
    writer = csv.writer(output)

    writer.writerow(
        [
            "ID",
            "Card Number",
            "Card Name",
            "Status",
            "Partner",
            "Checkout Limit",
            "Hold Limit",
            "Loan Period Days",
            "Renewal Limit",
            "Exempt From Fines",
            "Fine Cap",
            "Deposit Required",
            "Deposit Amount",
            "Issued Date",
            "Expiry Date",
            "Total Checkouts",
            "Current Checkouts",
            "Current Holds",
            "Current Fines",
            "Issued By",
        ]
    )

    for c in cards:
        writer.writerow(
            [
                c.id,
                c.card_number,
                c.card_name,
                c.status,
                c.partner.name if c.partner else "",
                c.checkout_limit,
                c.hold_limit,
                c.loan_period_days,
                c.renewal_limit,
                c.exempt_from_fines,
                c.fine_cap,
                c.deposit_required,
                c.deposit_amount,
                c.issued_date,
                c.expiry_date,
                c.total_checkouts,
                c.current_checkouts,
                c.current_holds,
                c.current_fines,
                c.issued_by.full_name if c.issued_by else "",
            ]
        )

    output.seek(0)

    logger.info(
        f"Exported {len(cards)} institutional cards to CSV", extra={"user_id": current_user.id}
    )

    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv",
        headers={
            "Content-Disposition": f"attachment; filename=institutional_cards_{date.today()}.csv"
        },
    )
