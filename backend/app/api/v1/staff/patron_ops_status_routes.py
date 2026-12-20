# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Staff patron routes: block, status change, activity."""

from datetime import timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ....core.database import get_db
from ....core.shortcuts import get_or_404
from ....core.rate_limit import limiter
from ....models.catalog import CatalogItem
from ....models.circulation import Checkout, Hold, HoldStatus
from ....models.fine import Fine
from ....models.user import (
    User,
)
from ....schemas.user import UserResponse
from ..dependencies import require_staff


from .patrons_schemas import (
    PatronActivityListResponse,
    PatronActivityResponse,
    PatronBlock,
    PatronStatusUpdate,
)

router = APIRouter()


# =============================================================================
# Patron lifecycle / circulation action routes (per-patron)
# Moved from staff/main.py during package-split refactor.
# =============================================================================


@router.post("/{patron_id}/block", response_model=UserResponse)
@limiter.limit("10/minute")
async def block_unblock_patron(
    request: Request,
    patron_id: int,
    block_data: PatronBlock,
    staff_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """Block or unblock a patron account (legacy endpoint).

    For more granular control including suspension, use POST /patrons/{patron_id}/status instead.
    """
    from ....services.suspension_service import block_patron, unblock_patron

    patron = await get_or_404(db, User, patron_id, "Patron not found")

    try:
        if block_data.blocked:
            await block_patron(
                patron=patron,
                db=db,
                reason=block_data.reason or "Blocked by staff",
                blocked_by_id=staff_user.id,
            )
        else:
            await unblock_patron(
                patron=patron,
                db=db,
                unblocked_by_id=staff_user.id,
            )

        await db.commit()
        await db.refresh(patron)
        return patron
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)) from e


@router.post("/{patron_id}/status", response_model=UserResponse)
@limiter.limit("10/minute")
async def update_patron_status(
    request: Request,
    patron_id: int,
    status_data: PatronStatusUpdate,
    staff_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """Update patron account status (block/unblock/suspend/unsuspend).

    Note: Deceased patrons cannot be blocked, suspended, or have their status changed.
    """
    from ....services.suspension_service import (
        block_patron,
        unblock_patron,
        suspend_patron,
        lift_suspension,
    )

    patron = await get_or_404(db, User, patron_id, "Patron not found")

    try:
        if status_data.action == "block":
            if not status_data.reason:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Reason is required for blocking a patron",
                )
            await block_patron(
                patron=patron,
                db=db,
                reason=status_data.reason,
                blocked_by_id=staff_user.id,
            )

        elif status_data.action == "unblock":
            await unblock_patron(
                patron=patron,
                db=db,
                unblocked_by_id=staff_user.id,
            )

        elif status_data.action == "suspend":
            if not status_data.reason:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Reason is required for suspending a patron",
                )
            await suspend_patron(
                patron=patron,
                db=db,
                reason=status_data.reason,
                suspended_by_id=staff_user.id,
                suspended_until=status_data.suspended_until,
            )

        elif status_data.action == "unsuspend":
            await lift_suspension(
                patron=patron,
                db=db,
                lifted_by_id=staff_user.id,
            )

        await db.commit()
        await db.refresh(patron)
        return patron

    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)) from e


@router.get("/{patron_id}/activity", response_model=PatronActivityListResponse)
async def get_patron_activity(
    patron_id: int,
    activity_type: Optional[str] = Query(None, description="Filter by activity type"),
    page: int = Query(1, ge=1),
    per_page: int = Query(20, ge=1, le=100),
    staff_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """Get activity timeline for a patron."""
    patron = await get_or_404(db, User, patron_id, "Patron not found")

    activities: list[PatronActivityResponse] = []

    checkouts_result = await db.execute(
        select(Checkout, CatalogItem)
        .outerjoin(CatalogItem, Checkout.item_id == CatalogItem.id)
        .where(Checkout.user_id == patron_id)
        .order_by(Checkout.checked_out_at.desc())
    )
    for checkout, item in checkouts_result.all():
        title = item.title if item else "Unknown Item"
        author = item.author if item else None
        activities.append(
            PatronActivityResponse(
                id=checkout.id * 10000,
                patron_id=patron_id,
                activity_type="checkout",
                description=f"Checked out: {title}",
                item_id=checkout.item_id,
                item_title=item.title if item else None,
                item_author=author,
                checkout_id=checkout.id,
                created_at=checkout.checked_out_at,
            )
        )
        if checkout.returned_at:
            activities.append(
                PatronActivityResponse(
                    id=checkout.id * 10000 + 1,
                    patron_id=patron_id,
                    activity_type="return",
                    description=f"Returned: {title}",
                    item_id=checkout.item_id,
                    item_title=item.title if item else None,
                    item_author=author,
                    checkout_id=checkout.id,
                    created_at=checkout.returned_at,
                )
            )
        if checkout.renewal_count > 0:
            activities.append(
                PatronActivityResponse(
                    id=checkout.id * 10000 + 2,
                    patron_id=patron_id,
                    activity_type="renewal",
                    description=f"Renewed ({checkout.renewal_count}x): {title}",
                    item_id=checkout.item_id,
                    item_title=item.title if item else None,
                    item_author=author,
                    checkout_id=checkout.id,
                    created_at=checkout.due_date - timedelta(days=14 * checkout.renewal_count),
                )
            )

    holds_result = await db.execute(
        select(Hold, CatalogItem)
        .outerjoin(CatalogItem, Hold.item_id == CatalogItem.id)
        .where(Hold.user_id == patron_id)
        .order_by(Hold.created_at.desc())
    )
    for hold, item in holds_result.all():
        title = item.title if item else "Unknown Item"
        author = item.author if item else None
        activities.append(
            PatronActivityResponse(
                id=hold.id * 10000 + 5000,
                patron_id=patron_id,
                activity_type="hold_placed",
                description=f"Placed hold: {title}",
                item_id=hold.item_id,
                item_title=item.title if item else None,
                item_author=author,
                hold_id=hold.id,
                created_at=hold.created_at,
            )
        )
        _hold_status_map = {
            HoldStatus.fulfilled: ("hold_fulfilled", "Hold fulfilled", hold.notified_at),
            HoldStatus.cancelled: ("hold_cancelled", "Hold cancelled", hold.expires_at),
            HoldStatus.expired: ("hold_expired", "Hold expired", hold.expires_at),
        }
        if hold.status in _hold_status_map:
            act_type, act_desc, fallback_date = _hold_status_map[hold.status]
            activities.append(
                PatronActivityResponse(
                    id=hold.id * 10000 + 5001 + list(_hold_status_map.keys()).index(hold.status),
                    patron_id=patron_id,
                    activity_type=act_type,
                    description=f"{act_desc}: {title}",
                    item_id=hold.item_id,
                    item_title=item.title if item else None,
                    item_author=author,
                    hold_id=hold.id,
                    created_at=fallback_date or hold.created_at,
                )
            )

    fines_result = await db.execute(
        select(Fine).where(Fine.user_id == patron_id).order_by(Fine.created_at.desc())
    )
    for fine in fines_result.scalars().all():
        activities.append(
            PatronActivityResponse(
                id=fine.id * 10000 + 8000,
                patron_id=patron_id,
                activity_type="fine_created",
                description=f"Fine assessed: ${fine.amount:.2f} - {fine.description or fine.fine_type}",
                fine_id=fine.id,
                fine_amount=str(fine.amount),
                checkout_id=fine.checkout_id,
                created_at=fine.created_at,
            )
        )
        if fine.paid_at:
            activities.append(
                PatronActivityResponse(
                    id=fine.id * 10000 + 8001,
                    patron_id=patron_id,
                    activity_type="fine_paid",
                    description=f"Fine paid: ${fine.amount_paid:.2f}",
                    fine_id=fine.id,
                    fine_amount=str(fine.amount_paid),
                    created_at=fine.paid_at,
                )
            )
        if fine.waived_at:
            activities.append(
                PatronActivityResponse(
                    id=fine.id * 10000 + 8002,
                    patron_id=patron_id,
                    activity_type="fine_waived",
                    description=f"Fine waived: ${fine.amount - fine.amount_paid:.2f}",
                    fine_id=fine.id,
                    fine_amount=str(fine.amount - fine.amount_paid),
                    staff_id=fine.waived_by_id,
                    created_at=fine.waived_at,
                )
            )

    activities.append(
        PatronActivityResponse(
            id=patron_id * 10000 + 9000,
            patron_id=patron_id,
            activity_type="account_created",
            description="Account created",
            created_at=patron.created_at,
        )
    )

    if activity_type:
        activities = [a for a in activities if a.activity_type == activity_type]

    activities.sort(key=lambda x: x.created_at, reverse=True)
    total = len(activities)
    offset = (page - 1) * per_page
    paginated_activities = activities[offset : offset + per_page]
    has_more = offset + per_page < total

    return PatronActivityListResponse(
        activities=paginated_activities,
        total=total,
        page=page,
        per_page=per_page,
        has_more=has_more,
    )
