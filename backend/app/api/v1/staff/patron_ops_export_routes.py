# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Staff patron routes: the bulk-operations router and patron export."""

from datetime import datetime, timezone
from decimal import Decimal
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ....core.database import get_db
from ....models.circulation import Checkout, CheckoutStatus, Hold, HoldStatus
from ....models.fine import Fine, FineStatus
from ....models.user import (
    User,
    UserRole,
)
from ..dependencies import require_staff


from .patrons_schemas import (
    PatronExportData,
    PatronExportResponse,
)
from .patron_bulk_routes import router as patron_bulk_router

router = APIRouter()


router.include_router(patron_bulk_router)


@router.get("/export", response_model=PatronExportResponse)
async def export_patrons(
    patron_ids: Optional[str] = Query(
        None, description="Comma-separated patron IDs to export (exports all if not provided)"
    ),
    status_filter: Optional[str] = Query(
        None, description="Filter by status: active, blocked, or all"
    ),
    format: str = Query("json", description="Export format: json, csv"),
    staff_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """Export patron data for reporting purposes."""
    from fastapi.responses import Response
    import csv
    import io

    query = select(User).where(User.role == UserRole.PATRON)

    if patron_ids:
        try:
            ids = [int(i.strip()) for i in patron_ids.split(",") if i.strip()]
            if ids:
                query = query.where(User.id.in_(ids))
        except ValueError:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid patron IDs format"
            ) from None

    if status_filter == "active":
        query = query.where(User.is_active == True)
    elif status_filter == "blocked":
        query = query.where(User.is_active == False)

    current_checkouts_sq = (
        select(Checkout.user_id, func.count(Checkout.id).label("cnt"))
        .where(Checkout.status.in_([CheckoutStatus.active, CheckoutStatus.overdue]))
        .group_by(Checkout.user_id)
    ).subquery()

    total_checkouts_sq = (
        select(Checkout.user_id, func.count(Checkout.id).label("cnt")).group_by(Checkout.user_id)
    ).subquery()

    current_holds_sq = (
        select(Hold.user_id, func.count(Hold.id).label("cnt"))
        .where(Hold.status.in_([HoldStatus.pending, HoldStatus.ready]))
        .group_by(Hold.user_id)
    ).subquery()

    fines_balance_sq = (
        select(Fine.user_id, func.sum(Fine.amount - Fine.amount_paid).label("balance"))
        .where(Fine.status.in_([FineStatus.unpaid, FineStatus.partial]))
        .group_by(Fine.user_id)
    ).subquery()

    export_query = (
        query.outerjoin(current_checkouts_sq, User.id == current_checkouts_sq.c.user_id)
        .outerjoin(total_checkouts_sq, User.id == total_checkouts_sq.c.user_id)
        .outerjoin(current_holds_sq, User.id == current_holds_sq.c.user_id)
        .outerjoin(fines_balance_sq, User.id == fines_balance_sq.c.user_id)
        .add_columns(
            func.coalesce(current_checkouts_sq.c.cnt, 0).label("current_checkouts"),
            func.coalesce(total_checkouts_sq.c.cnt, 0).label("total_checkouts"),
            func.coalesce(current_holds_sq.c.cnt, 0).label("current_holds"),
            func.coalesce(fines_balance_sq.c.balance, Decimal("0.00")).label("fines_balance"),
        )
        .order_by(User.last_name, User.first_name)
    )

    result = await db.execute(export_query)
    rows = result.all()

    patron_data = []
    for row in rows:
        patron = row[0]
        patron_data.append(
            PatronExportData(
                id=patron.id,
                first_name=patron.first_name,
                last_name=patron.last_name,
                email=patron.email,
                library_card=patron.library_card,
                phone=patron.phone,
                address=patron.address,
                is_active=patron.is_active,
                created_at=patron.created_at.isoformat(),
                fines_balance=row.fines_balance,
                current_checkouts=row.current_checkouts,
                current_holds=row.current_holds,
                total_checkouts=row.total_checkouts,
            )
        )

    if format == "csv":
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(
            [
                "ID",
                "First Name",
                "Last Name",
                "Email",
                "Library Card",
                "Phone",
                "Address",
                "Status",
                "Member Since",
                "Fines Balance",
                "Current Checkouts",
                "Current Holds",
                "Total Checkouts",
            ]
        )
        for p in patron_data:
            writer.writerow(
                [
                    p.id,
                    p.first_name,
                    p.last_name,
                    p.email,
                    p.library_card or "",
                    p.phone or "",
                    p.address or "",
                    "Active" if p.is_active else "Blocked",
                    p.created_at,
                    f"${p.fines_balance:.2f}",
                    p.current_checkouts,
                    p.current_holds,
                    p.total_checkouts,
                ]
            )
        csv_content = output.getvalue()
        return Response(
            content=csv_content,
            media_type="text/csv",
            headers={"Content-Disposition": "attachment; filename=patrons_export.csv"},
        )

    return PatronExportResponse(
        patrons=patron_data,
        total_count=len(patron_data),
        exported_at=datetime.now(timezone.utc).isoformat(),
    )
