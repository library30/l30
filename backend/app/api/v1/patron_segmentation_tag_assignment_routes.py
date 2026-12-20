# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Patron segmentation routes: assigning tags to patrons."""

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ...core.database import get_db
from ...core.rate_limit import limiter
from ...models.patron_segmentation import (
    PatronTag,
    Tag,
)
from ...models.user import User
from .dependencies import require_staff
from .patron_segmentation_helpers import (
    BulkTagAssignment,
    BulkTagAssignmentResponse,
    PatronTagAssignment,
    PatronTagResponse,
)

router = APIRouter()


# =============================================================================
# Patron Tag Assignment Endpoints
# =============================================================================


@router.get("/patrons/{patron_id}/tags", response_model=list[PatronTagResponse])
async def get_patron_tags(
    patron_id: int,
    staff_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """Get all tags assigned to a patron."""
    # Verify patron exists
    patron_result = await db.execute(select(User).where(User.id == patron_id))
    if not patron_result.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Patron not found")

    result = await db.execute(
        select(PatronTag, Tag)
        .join(Tag, PatronTag.tag_id == Tag.id)
        .where(PatronTag.patron_id == patron_id)
        .order_by(Tag.name)
    )

    return [
        PatronTagResponse(
            id=pt.id,
            tag_id=tag.id,
            tag_name=tag.name,
            tag_color=tag.color,
            assigned_at=pt.assigned_at,
            notes=pt.notes,
        )
        for pt, tag in result.all()
    ]


@router.post(
    "/patrons/{patron_id}/tags",
    response_model=PatronTagResponse,
    status_code=status.HTTP_201_CREATED,
)
@limiter.limit("60/minute")
async def assign_tag_to_patron(
    request: Request,
    patron_id: int,
    assignment: PatronTagAssignment,
    staff_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """Assign a tag to a patron."""
    # Verify patron exists
    patron_result = await db.execute(select(User).where(User.id == patron_id))
    if not patron_result.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Patron not found")

    # Verify tag exists and is active
    tag_result = await db.execute(
        select(Tag).where(Tag.id == assignment.tag_id, Tag.is_active == True)
    )
    tag = tag_result.scalar_one_or_none()
    if not tag:
        raise HTTPException(status_code=404, detail="Tag not found or inactive")

    # Check if already assigned
    existing = await db.execute(
        select(PatronTag).where(
            PatronTag.patron_id == patron_id,
            PatronTag.tag_id == assignment.tag_id,
        )
    )
    if existing.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Tag already assigned to this patron",
        )

    patron_tag = PatronTag(
        patron_id=patron_id,
        tag_id=assignment.tag_id,
        assigned_by_id=staff_user.id,
        notes=assignment.notes,
    )
    db.add(patron_tag)
    await db.commit()
    await db.refresh(patron_tag)

    return PatronTagResponse(
        id=patron_tag.id,
        tag_id=tag.id,
        tag_name=tag.name,
        tag_color=tag.color,
        assigned_at=patron_tag.assigned_at,
        notes=patron_tag.notes,
    )


@router.delete("/patrons/{patron_id}/tags/{tag_id}", status_code=status.HTTP_204_NO_CONTENT)
@router.get("/patrons/{patron_id}/tags/{tag_id}", status_code=status.HTTP_204_NO_CONTENT)
@limiter.limit("60/minute")
async def remove_tag_from_patron(
    request: Request,
    patron_id: int,
    tag_id: int,
    staff_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """Remove a tag from a patron."""
    result = await db.execute(
        select(PatronTag).where(
            PatronTag.patron_id == patron_id,
            PatronTag.tag_id == tag_id,
        )
    )
    patron_tag = result.scalar_one_or_none()

    if not patron_tag:
        raise HTTPException(status_code=404, detail="Tag assignment not found")

    await db.delete(patron_tag)
    await db.commit()


@router.post("/tags/bulk-assign", response_model=BulkTagAssignmentResponse)
@router.get("/tags/bulk-assign", response_model=BulkTagAssignmentResponse)
@limiter.limit("10/minute")
async def bulk_assign_tag(
    request: Request,
    assignment: BulkTagAssignment,
    staff_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """Assign a tag to multiple patrons at once."""
    # Verify tag exists and is active
    tag_result = await db.execute(
        select(Tag).where(Tag.id == assignment.tag_id, Tag.is_active == True)
    )
    tag = tag_result.scalar_one_or_none()
    if not tag:
        raise HTTPException(status_code=404, detail="Tag not found or inactive")

    # Bulk load: find which patron_ids actually exist
    valid_patrons_result = await db.execute(
        select(User.id).where(User.id.in_(assignment.patron_ids))
    )
    valid_patron_ids = {row[0] for row in valid_patrons_result.all()}

    # Bulk load: find which patron_ids already have this tag
    existing_result = await db.execute(
        select(PatronTag.patron_id).where(
            PatronTag.patron_id.in_(assignment.patron_ids),
            PatronTag.tag_id == assignment.tag_id,
        )
    )
    already_assigned_ids = {row[0] for row in existing_result.all()}

    # Compute set of patron_ids to assign (exist AND not already assigned)
    to_assign_ids = valid_patron_ids - already_assigned_ids

    # Bulk insert new assignments
    for patron_id in to_assign_ids:
        db.add(
            PatronTag(
                patron_id=patron_id,
                tag_id=assignment.tag_id,
                assigned_by_id=staff_user.id,
                notes=assignment.notes,
            )
        )

    assigned_count = len(to_assign_ids)
    skipped_count = len(assignment.patron_ids) - assigned_count

    await db.commit()

    return BulkTagAssignmentResponse(
        assigned=assigned_count,
        skipped=skipped_count,
        total_requested=len(assignment.patron_ids),
    )
