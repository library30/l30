# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Patron segmentation routes: patron groups."""

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from ...core.database import get_db
from ...core.shortcuts import get_or_404
from ...core.rate_limit import limiter
from ...models.patron_segmentation import (
    PatronGroup,
    PatronGroupMember,
)
from ...models.user import User
from .dependencies import require_admin, require_staff
from .patron_segmentation_helpers import (
    GroupCreate,
    GroupDetailResponse,
    GroupListResponse,
    GroupMemberResponse,
    GroupResponse,
    GroupUpdate,
)

router = APIRouter()


# =============================================================================
# Group Endpoints
# =============================================================================


@router.get("/patron-groups", response_model=GroupListResponse)
async def list_groups(
    search: Optional[str] = Query(None, description="Search by group name"),
    include_inactive: bool = Query(False, description="Include inactive groups"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    staff_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """List all patron groups with member counts."""
    query = select(PatronGroup)
    count_query = select(func.count(PatronGroup.id))

    if not include_inactive:
        query = query.where(PatronGroup.is_active == True)
        count_query = count_query.where(PatronGroup.is_active == True)

    if search:
        safe_search = search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        query = query.where(PatronGroup.name.ilike(f"%{safe_search}%"))
        count_query = count_query.where(PatronGroup.name.ilike(f"%{safe_search}%"))

    # Get total count
    total_result = await db.execute(count_query)
    total = total_result.scalar() or 0

    # Get groups with member counts in a single query via LEFT JOIN + GROUP BY
    groups_with_counts_query = select(
        PatronGroup, func.count(PatronGroupMember.id).label("member_count")
    ).outerjoin(PatronGroupMember, PatronGroupMember.group_id == PatronGroup.id)
    if not include_inactive:
        groups_with_counts_query = groups_with_counts_query.where(PatronGroup.is_active == True)
    if search:
        safe_search_g = search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        groups_with_counts_query = groups_with_counts_query.where(
            PatronGroup.name.ilike(f"%{safe_search_g}%")
        )
    groups_with_counts_query = (
        groups_with_counts_query.options(selectinload(PatronGroup.created_by))
        .group_by(PatronGroup.id)
        .order_by(PatronGroup.name)
        .offset(offset)
        .limit(limit)
    )

    result = await db.execute(groups_with_counts_query)
    rows = result.all()

    group_responses = []
    for group, member_count in rows:
        group_responses.append(
            GroupResponse(
                id=group.id,
                name=group.name,
                description=group.description,
                is_active=group.is_active,
                allow_self_join=group.allow_self_join,
                max_members=group.max_members,
                member_count=member_count,
                created_at=getattr(group, "created_at", None),
                created_by_name=f"{group.created_by.first_name} {group.created_by.last_name}"
                if group.created_by
                else None,
            )
        )

    return GroupListResponse(groups=group_responses, total=total)


@router.post("/patron-groups", response_model=GroupResponse, status_code=status.HTTP_201_CREATED)
@limiter.limit("30/minute")
async def create_group(
    request: Request,
    group_data: GroupCreate,
    staff_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """Create a new patron group."""
    group = PatronGroup(
        name=group_data.name,
        description=group_data.description,
        allow_self_join=group_data.allow_self_join,
        max_members=group_data.max_members,
        created_by_id=staff_user.id,
    )
    db.add(group)
    await db.commit()
    await db.refresh(group)

    return GroupResponse(
        id=group.id,
        name=group.name,
        description=group.description,
        is_active=group.is_active,
        allow_self_join=group.allow_self_join,
        max_members=group.max_members,
        member_count=0,
        created_at=getattr(group, "created_at", None),
        created_by_name=f"{staff_user.first_name} {staff_user.last_name}",
    )


@router.get("/patron-groups/{group_id}", response_model=GroupDetailResponse)
async def get_group_detail(
    group_id: int,
    staff_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """Get group details including all members."""
    result = await db.execute(
        select(PatronGroup)
        .options(selectinload(PatronGroup.created_by))
        .where(PatronGroup.id == group_id)
    )
    group = result.scalar_one_or_none()

    if not group:
        raise HTTPException(status_code=404, detail="Group not found")

    # Get members with patron info
    members_result = await db.execute(
        select(PatronGroupMember, User)
        .join(User, PatronGroupMember.patron_id == User.id)
        .where(PatronGroupMember.group_id == group_id)
        .order_by(User.last_name, User.first_name)
    )

    members = [
        GroupMemberResponse(
            id=member.id,
            patron_id=patron.id,
            patron_name=f"{patron.first_name} {patron.last_name}",
            patron_email=patron.email,
            joined_at=member.joined_at,
            role=member.role,
            notes=member.notes,
        )
        for member, patron in members_result.all()
    ]

    return GroupDetailResponse(
        id=group.id,
        name=group.name,
        description=group.description,
        is_active=group.is_active,
        allow_self_join=group.allow_self_join,
        max_members=group.max_members,
        member_count=len(members),
        created_at=getattr(group, "created_at", None),
        created_by_name=f"{group.created_by.first_name} {group.created_by.last_name}"
        if group.created_by
        else None,
        members=members,
    )


@router.put("/patron-groups/{group_id}", response_model=GroupResponse)
@limiter.limit("30/minute")
async def update_group(
    request: Request,
    group_id: int,
    group_data: GroupUpdate,
    staff_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """Update a patron group."""
    group = await get_or_404(db, PatronGroup, group_id, "Group not found")

    update_data = group_data.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(group, field, value)

    await db.commit()
    await db.refresh(group)

    # Get member count
    count_result = await db.execute(
        select(func.count(PatronGroupMember.id)).where(PatronGroupMember.group_id == group.id)
    )
    member_count = count_result.scalar() or 0

    return GroupResponse(
        id=group.id,
        name=group.name,
        description=group.description,
        is_active=group.is_active,
        allow_self_join=group.allow_self_join,
        max_members=group.max_members,
        member_count=member_count,
        created_at=getattr(group, "created_at", None),
        created_by_name=None,
    )


@router.delete("/patron-groups/{group_id}", status_code=status.HTTP_204_NO_CONTENT)
@limiter.limit("10/minute")
async def delete_group(
    request: Request,
    group_id: int,
    staff_user: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Delete a patron group (admin only)."""
    group = await get_or_404(db, PatronGroup, group_id, "Group not found")

    await db.delete(group)
    await db.commit()
