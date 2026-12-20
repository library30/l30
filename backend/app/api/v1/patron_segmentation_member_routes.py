# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Patron segmentation routes: group members."""

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ...core.database import get_db
from ...core.shortcuts import get_or_404
from ...core.rate_limit import limiter
from ...models.patron_segmentation import (
    PatronGroup,
    PatronGroupMember,
)
from ...models.user import User
from .dependencies import require_staff
from .patron_segmentation_helpers import (
    BulkGroupMemberAdd,
    BulkMemberAddResponse,
    GroupMemberAdd,
    GroupMemberResponse,
)

router = APIRouter()


# =============================================================================
# Group Member Endpoints
# =============================================================================


@router.post(
    "/patron-groups/{group_id}/members",
    response_model=GroupMemberResponse,
    status_code=status.HTTP_201_CREATED,
)
@router.get(
    "/patron-groups/{group_id}/members",
    response_model=GroupMemberResponse,
    status_code=status.HTTP_201_CREATED,
)
@limiter.limit("60/minute")
async def add_group_member(
    request: Request,
    group_id: int,
    member_data: GroupMemberAdd,
    staff_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """Add a patron to a group."""
    # Verify group exists and is active
    group_result = await db.execute(
        select(PatronGroup).where(PatronGroup.id == group_id, PatronGroup.is_active == True)
    )
    group = group_result.scalar_one_or_none()
    if not group:
        raise HTTPException(status_code=404, detail="Group not found or inactive")

    # Check max members
    if group.max_members:
        count_result = await db.execute(
            select(func.count(PatronGroupMember.id)).where(PatronGroupMember.group_id == group_id)
        )
        current_count = count_result.scalar() or 0
        if current_count >= group.max_members:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Group has reached maximum capacity of {group.max_members} members",
            )

    # Verify patron exists
    patron = await get_or_404(db, User, member_data.patron_id, "Patron not found")

    # Check if already a member
    existing = await db.execute(
        select(PatronGroupMember).where(
            PatronGroupMember.group_id == group_id,
            PatronGroupMember.patron_id == member_data.patron_id,
        )
    )
    if existing.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Patron is already a member of this group",
        )

    member = PatronGroupMember(
        group_id=group_id,
        patron_id=member_data.patron_id,
        added_by_id=staff_user.id,
        role=member_data.role,
        notes=member_data.notes,
    )
    db.add(member)
    await db.commit()
    await db.refresh(member)

    return GroupMemberResponse(
        id=member.id,
        patron_id=patron.id,
        patron_name=f"{patron.first_name} {patron.last_name}",
        patron_email=patron.email,
        joined_at=member.joined_at,
        role=member.role,
        notes=member.notes,
    )


@router.post("/patron-groups/{group_id}/members/bulk", response_model=BulkMemberAddResponse)
@router.get("/patron-groups/{group_id}/members/bulk", response_model=BulkMemberAddResponse)
@limiter.limit("10/minute")
async def bulk_add_group_members(
    request: Request,
    group_id: int,
    member_data: BulkGroupMemberAdd,
    staff_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """Add multiple patrons to a group at once."""
    # Verify group exists and is active
    group_result = await db.execute(
        select(PatronGroup).where(PatronGroup.id == group_id, PatronGroup.is_active == True)
    )
    group = group_result.scalar_one_or_none()
    if not group:
        raise HTTPException(status_code=404, detail="Group not found or inactive")

    # Check current count for max members
    current_count = 0
    if group.max_members:
        count_result = await db.execute(
            select(func.count(PatronGroupMember.id)).where(PatronGroupMember.group_id == group_id)
        )
        current_count = count_result.scalar() or 0

    # Bulk load: find which patron_ids actually exist
    valid_patrons_result = await db.execute(
        select(User.id).where(User.id.in_(member_data.patron_ids))
    )
    valid_patron_ids = {row[0] for row in valid_patrons_result.all()}

    # Bulk load: find which patron_ids are already members of this group
    existing_members_result = await db.execute(
        select(PatronGroupMember.patron_id).where(
            PatronGroupMember.group_id == group_id,
            PatronGroupMember.patron_id.in_(member_data.patron_ids),
        )
    )
    already_member_ids = {row[0] for row in existing_members_result.all()}

    # Compute set of patron_ids to add (exist AND not already member)
    to_add_ids = valid_patron_ids - already_member_ids

    added_count = 0
    skipped_count = 0

    for patron_id in to_add_ids:
        # Check max members capacity
        if group.max_members and (current_count + added_count) >= group.max_members:
            skipped_count += len(to_add_ids) - added_count
            break

        db.add(
            PatronGroupMember(
                group_id=group_id,
                patron_id=patron_id,
                added_by_id=staff_user.id,
                role=member_data.role,
            )
        )
        added_count += 1

    # Count patrons that were invalid or already members
    skipped_count += len(member_data.patron_ids) - len(to_add_ids)

    await db.commit()

    return BulkMemberAddResponse(
        added=added_count,
        skipped=skipped_count,
        total_requested=len(member_data.patron_ids),
    )


@router.delete(
    "/patron-groups/{group_id}/members/{patron_id}", status_code=status.HTTP_204_NO_CONTENT
)
@router.get("/patron-groups/{group_id}/members/{patron_id}", status_code=status.HTTP_204_NO_CONTENT)
@limiter.limit("60/minute")
async def remove_group_member(
    request: Request,
    group_id: int,
    patron_id: int,
    staff_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """Remove a patron from a group."""
    result = await db.execute(
        select(PatronGroupMember).where(
            PatronGroupMember.group_id == group_id,
            PatronGroupMember.patron_id == patron_id,
        )
    )
    member = result.scalar_one_or_none()

    if not member:
        raise HTTPException(status_code=404, detail="Member not found in group")

    await db.delete(member)
    await db.commit()
