# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Staff patron routes: detail, context card, status filters, approval statuses, profile update."""

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from ....core.database import get_db
from ....middleware.pii_filter import pii_filtered
from ....core.shortcuts import get_or_404
from ....core.rate_limit import limiter
from ....models.user import (
    User,
)
from ....schemas.user import UserResponse, UserUpdate
from ..dependencies import require_staff
from ....services.reports.cache_invalidator import invalidate_patron_reports


from ....services.patron_context_service import (
    PatronContextCardResponse,
    assemble_patron_context_card,
    assemble_patron_detail_fields,
)
from .patron_ops_helpers import PatronDetailResponse

router = APIRouter()


@router.get("/{patron_id:int}", response_model=PatronDetailResponse)
@pii_filtered
async def get_patron_detail(
    patron_id: int,
    request: Request,
    current_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """Get detailed patron info including checkouts, holds, and fines."""
    patron = await get_or_404(db, User, patron_id, "Patron not found")

    # Audit log: staff viewed patron record
    from ....models.audit_log import AuditAction, AuditLog

    db.add(
        AuditLog(
            admin_id=current_user.id,
            target_user_id=patron.id,
            action=AuditAction.VIEWED,
            details={"resource_type": "patron_record", "endpoint": "get_patron_detail"},
            ip_address=request.client.host if request.client else None,
        )
    )
    await db.flush()

    checkouts, holds, fines, total_owed = await assemble_patron_detail_fields(patron_id, db)

    # Build from the ORM object rather than hand-listing kwargs. The old explicit
    # list passed 15 of UserResponse's ~30 fields, and pydantic silently defaulted
    # the rest -- so patron_type, language_preference and parental_consent_given
    # (COPPA consent) always read back as None/False to staff regardless of what
    # was actually on the record, and the detail view showed LESS than the list
    # view, which already does exactly this (see get_patrons above).
    return PatronDetailResponse(
        **UserResponse.model_validate(patron).model_dump(),
        checkouts=checkouts,
        holds=holds,
        fines=fines,
        total_fines_owed=total_owed,
    )


@router.get("/{patron_id}/context-card", response_model=PatronContextCardResponse)
@pii_filtered
async def get_patron_context_card(
    patron_id: int,
    request: Request,
    current_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """
    Get patron context card data for instant display when card is scanned.

    Provides comprehensive patron information for staff to deliver personalized service:
    - Photo for verification
    - Preferred name and pronouns
    - Account alerts (fines, blocks, notes)
    - Last visit and checkout frequency
    - Current checkouts and holds
    - Reading preferences and recent genres
    - Staff notes
    - Loyalty program status
    """
    patron = await get_or_404(db, User, patron_id, "Patron not found")

    # Audit log: staff viewed patron context card
    from ....models.audit_log import AuditAction, AuditLog

    db.add(
        AuditLog(
            admin_id=current_user.id,
            target_user_id=patron.id,
            action=AuditAction.VIEWED,
            details={"resource_type": "patron_record", "endpoint": "get_patron_context_card"},
            ip_address=request.client.host if request.client else None,
        )
    )
    await db.flush()

    return await assemble_patron_context_card(patron_id, patron, db)


class PatronStatusFilterOption(BaseModel):
    key: str
    label: str
    filter_type: str


@router.get("/status-filters", response_model=list[PatronStatusFilterOption])
@limiter.limit("60/minute")
async def get_patron_status_filters(
    request: Request,
    staff_user: User = Depends(require_staff),
):
    """Get all available patron status filter options for search forms.

    Returns the standard patron status filters used in patron search and management interfaces.
    These filters determine which patron records are displayed based on their account status.

    Filter Types:
    - none: Shows all patrons regardless of status
    - exclude_blocked: Shows only patrons who are not blocked
    - only_blocked: Shows only patrons who are blocked
    """
    filters = [
        PatronStatusFilterOption(key="all", label="All Patrons", filter_type="none"),
        PatronStatusFilterOption(key="active", label="Active Only", filter_type="exclude_blocked"),
        PatronStatusFilterOption(key="blocked", label="Blocked Only", filter_type="only_blocked"),
    ]
    return filters


class ApprovalStatusOption(BaseModel):
    key: str
    label: str
    description: str | None = None


@router.get("/config/approval-statuses", response_model=list[ApprovalStatusOption])
@limiter.limit("60/minute")
async def get_approval_statuses(
    request: Request,
    current_user: User = Depends(require_staff),
):
    """Get available approval status options for patron requests.

    Returns the standard approval statuses used for patron-related decisions
    and requests (e.g., card applications, policy exceptions).
    """
    return [
        ApprovalStatusOption(
            key="pending",
            label="Pending",
            description="Awaiting review and decision",
        ),
        ApprovalStatusOption(
            key="approved",
            label="Approved",
            description="Request has been approved",
        ),
        ApprovalStatusOption(
            key="rejected",
            label="Rejected",
            description="Request has been rejected",
        ),
    ]


@router.put("/{patron_id}", response_model=UserResponse)
@limiter.limit("30/minute")
@pii_filtered
async def update_patron(
    request: Request,
    patron_id: int,
    patron_update: UserUpdate,
    current_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """Update patron information."""
    from ....models.audit_log import AuditAction, AuditLog

    if patron_id == current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Cannot edit your own patron record through staff tools",
        )

    patron = await get_or_404(db, User, patron_id, "Patron not found")

    update_data = patron_update.model_dump(exclude_unset=True)

    # Capture before state for audit trail
    changes = {}
    for field, new_value in update_data.items():
        old_value = getattr(patron, field, None)
        old_str = str(old_value) if old_value is not None else None
        new_str = str(new_value) if new_value is not None else None
        if old_str != new_str:
            changes[field] = {"old": old_str, "new": new_str}

    # Apply updates
    for field, value in update_data.items():
        setattr(patron, field, value)

    # Audit log if any changes detected
    if changes:
        audit_log = AuditLog(
            admin_id=current_user.id,
            target_user_id=patron.id,
            action=AuditAction.UPDATE_USER,
            details={"changes": changes, "edited_by": current_user.email},
        )
        db.add(audit_log)

    await db.commit()

    # Re-fetch to avoid MissingGreenlet
    # error during UserResponse serialization
    from sqlalchemy import select as sa_select

    result = await db.execute(sa_select(User).where(User.id == patron_id))
    patron = result.scalar_one()

    # Invalidate patron report cache after profile update
    await invalidate_patron_reports()

    return patron
