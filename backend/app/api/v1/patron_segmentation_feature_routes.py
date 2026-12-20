# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Patron segmentation routes: group stats, messaging, export, and patron search by tag or group."""

from decimal import Decimal

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ...core.database import get_db
from ...core.shortcuts import get_or_404
from ...core.rate_limit import limiter
from ...models.circulation import Checkout, CheckoutStatus
from ...models.fine import Fine, FineStatus
from ...models.patron_segmentation import (
    PatronGroup,
    PatronGroupMember,
    PatronTag,
    Tag,
)
from ...models.user import User
from .dependencies import require_staff
from app.core.datetime_utils import utc_now
from .patron_segmentation_helpers import (
    GroupExportResponse,
    GroupMessageRequest,
    GroupMessageResponse,
    GroupStatsResponse,
)

router = APIRouter()


# =============================================================================
# Group Features Endpoints
# =============================================================================


@router.get("/patron-groups/{group_id}/stats", response_model=GroupStatsResponse)
async def get_group_stats(
    group_id: int,
    staff_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """Get statistics for a patron group."""
    # Verify group exists
    group = await get_or_404(db, PatronGroup, group_id, "Group not found")

    # Get member IDs
    members_result = await db.execute(
        select(PatronGroupMember.patron_id).where(PatronGroupMember.group_id == group_id)
    )
    member_ids = [row[0] for row in members_result.all()]

    if not member_ids:
        return GroupStatsResponse(
            group_id=group.id,
            group_name=group.name,
            member_count=0,
            total_checkouts=0,
            active_checkouts=0,
            total_fines=Decimal("0.00"),
            unpaid_fines=Decimal("0.00"),
        )

    # Get checkout stats
    total_checkouts_result = await db.execute(
        select(func.count(Checkout.id)).where(Checkout.user_id.in_(member_ids))
    )
    total_checkouts = total_checkouts_result.scalar() or 0

    active_checkouts_result = await db.execute(
        select(func.count(Checkout.id)).where(
            Checkout.user_id.in_(member_ids),
            Checkout.status.in_([CheckoutStatus.active, CheckoutStatus.overdue]),
        )
    )
    active_checkouts = active_checkouts_result.scalar() or 0

    # Get fines stats
    total_fines_result = await db.execute(
        select(func.coalesce(func.sum(Fine.amount), 0)).where(Fine.user_id.in_(member_ids))
    )
    total_fines = Decimal(str(total_fines_result.scalar() or 0))

    unpaid_fines_result = await db.execute(
        select(func.coalesce(func.sum(Fine.amount - Fine.amount_paid), 0)).where(
            Fine.user_id.in_(member_ids),
            Fine.status.in_([FineStatus.unpaid, FineStatus.partial]),
        )
    )
    unpaid_fines = Decimal(str(unpaid_fines_result.scalar() or 0))

    return GroupStatsResponse(
        group_id=group.id,
        group_name=group.name,
        member_count=len(member_ids),
        total_checkouts=total_checkouts,
        active_checkouts=active_checkouts,
        total_fines=total_fines,
        unpaid_fines=unpaid_fines,
    )


@router.post("/patron-groups/{group_id}/message", response_model=GroupMessageResponse)
@router.get("/patron-groups/{group_id}/message", response_model=GroupMessageResponse)
@limiter.limit("5/minute")
async def send_group_message(
    request: Request,
    group_id: int,
    message_data: GroupMessageRequest,
    staff_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """Send a message to all members of a group (placeholder for notification system)."""
    # Verify group exists
    group = await get_or_404(db, PatronGroup, group_id, "Group not found")

    # Get member emails
    members_result = await db.execute(
        select(User.email)
        .join(PatronGroupMember, PatronGroupMember.patron_id == User.id)
        .where(PatronGroupMember.group_id == group_id)
    )
    emails = [row[0] for row in members_result.all()]

    # In a real implementation, this would queue notifications
    # For now, return a summary of what would be sent
    return GroupMessageResponse(
        status="queued",
        group_id=group_id,
        group_name=group.name,
        recipient_count=len(emails),
        subject=message_data.subject,
        message_preview=message_data.message[:100] + "..."
        if len(message_data.message) > 100
        else message_data.message,
    )


@router.get("/patron-groups/{group_id}/export", response_model=GroupExportResponse)
async def export_group_members(
    group_id: int,
    staff_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """Export group member list with patron details."""
    # Verify group exists
    group = await get_or_404(db, PatronGroup, group_id, "Group not found")

    # Get members with full patron info
    members_result = await db.execute(
        select(PatronGroupMember, User)
        .join(User, PatronGroupMember.patron_id == User.id)
        .where(PatronGroupMember.group_id == group_id)
        .order_by(User.last_name, User.first_name)
    )

    members = []
    for member, patron in members_result.all():
        members.append(
            {
                "id": patron.id,
                "first_name": patron.first_name,
                "last_name": patron.last_name,
                "email": patron.email,
                "phone": patron.phone,
                "library_card": patron.library_card,
                "joined_group_at": member.joined_at.isoformat() if member.joined_at else None,
                "role": member.role,
            }
        )

    return GroupExportResponse(
        group_name=group.name,
        exported_at=utc_now(),
        member_count=len(members),
        members=members,
    )


# =============================================================================
# Patron Search with Tags/Groups Filter
# =============================================================================


@router.get("/patrons/by-tag/{tag_id}")
async def get_patrons_by_tag(
    tag_id: int,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    staff_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """Get all patrons with a specific tag."""
    # Verify tag exists
    tag = await get_or_404(db, Tag, tag_id, "Tag not found")

    # Count total
    count_result = await db.execute(
        select(func.count(PatronTag.id)).where(PatronTag.tag_id == tag_id)
    )
    total = count_result.scalar() or 0

    # Get patrons
    result = await db.execute(
        select(User)
        .join(PatronTag, PatronTag.patron_id == User.id)
        .where(PatronTag.tag_id == tag_id)
        .order_by(User.last_name, User.first_name)
        .offset(offset)
        .limit(limit)
    )
    patrons = result.scalars().all()

    return {
        "tag": {"id": tag.id, "name": tag.name, "color": tag.color},
        "patrons": [
            {
                "id": p.id,
                "first_name": p.first_name,
                "last_name": p.last_name,
                "email": p.email,
                "library_card": p.library_card,
                "is_active": p.is_active,
            }
            for p in patrons
        ],
        "total": total,
    }


@router.get("/patrons/by-group/{group_id}")
async def get_patrons_by_group(
    group_id: int,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    staff_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """Get all patrons in a specific group."""
    # Verify group exists
    group = await get_or_404(db, PatronGroup, group_id, "Group not found")

    # Count total
    count_result = await db.execute(
        select(func.count(PatronGroupMember.id)).where(PatronGroupMember.group_id == group_id)
    )
    total = count_result.scalar() or 0

    # Get patrons
    result = await db.execute(
        select(User, PatronGroupMember)
        .join(PatronGroupMember, PatronGroupMember.patron_id == User.id)
        .where(PatronGroupMember.group_id == group_id)
        .order_by(User.last_name, User.first_name)
        .offset(offset)
        .limit(limit)
    )

    return {
        "group": {"id": group.id, "name": group.name},
        "patrons": [
            {
                "id": p.id,
                "first_name": p.first_name,
                "last_name": p.last_name,
                "email": p.email,
                "library_card": p.library_card,
                "is_active": p.is_active,
                "role_in_group": m.role,
            }
            for p, m in result.all()
        ],
        "total": total,
    }
