# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""
Patron Segmentation API Endpoints

This module provides endpoints for:
- Tag management (CRUD, assign/remove from patrons)
- Patron group management (CRUD, member management)
- Group operations (statistics, messaging, export)
"""

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ...core.database import get_db
from ...core.shortcuts import get_or_404
from ...core.rate_limit import limiter
from ...models.patron_segmentation import (
    SYSTEM_TAGS,
    PatronTag,
    Tag,
    TagColor,
)
from ...models.user import User
from .dependencies import require_admin, require_staff
from .patron_segmentation_tag_assignment_routes import router as tag_assignment_router
from .patron_segmentation_group_routes import router as group_router
from .patron_segmentation_member_routes import router as member_router
from .patron_segmentation_feature_routes import router as feature_router

router = APIRouter(prefix="/staff", tags=["patron-segmentation"])


# =============================================================================
# Pydantic Schemas - Tags
# =============================================================================


class TagCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    color: str = Field(default=TagColor.BLUE.value)
    description: Optional[str] = Field(None, max_length=255)


class TagUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=100)
    color: Optional[str] = None
    description: Optional[str] = Field(None, max_length=255)
    is_active: Optional[bool] = None


class TagResponse(BaseModel):
    id: int
    name: str
    color: str
    description: Optional[str]
    is_custom: bool
    is_active: bool
    patron_count: int = 0

    class Config:
        from_attributes = True


class TagListResponse(BaseModel):
    tags: list[TagResponse]
    total: int


# =============================================================================
# Tag Endpoints
# =============================================================================


@router.get("/tags", response_model=TagListResponse)
async def list_tags(
    search: Optional[str] = Query(None, description="Search by tag name"),
    include_inactive: bool = Query(False, description="Include inactive tags"),
    page: int = Query(1, ge=1, description="Page number"),
    limit: int = Query(50, ge=1, le=200, description="Items per page"),
    staff_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """List all tags with patron counts."""
    offset = (page - 1) * limit
    query = select(Tag)
    count_query = select(func.count(Tag.id))

    if not include_inactive:
        query = query.where(Tag.is_active == True)
        count_query = count_query.where(Tag.is_active == True)

    if search:
        safe_search = search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        query = query.where(Tag.name.ilike(f"%{safe_search}%"))
        count_query = count_query.where(Tag.name.ilike(f"%{safe_search}%"))

    # Get total count
    total_result = await db.execute(count_query)
    total = total_result.scalar() or 0

    # Get tags with patron counts in a single query via LEFT JOIN + GROUP BY
    tags_with_counts_query = select(Tag, func.count(PatronTag.id).label("patron_count")).outerjoin(
        PatronTag, PatronTag.tag_id == Tag.id
    )
    if not include_inactive:
        tags_with_counts_query = tags_with_counts_query.where(Tag.is_active == True)
    if search:
        safe_search_q = search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        tags_with_counts_query = tags_with_counts_query.where(Tag.name.ilike(f"%{safe_search_q}%"))
    tags_with_counts_query = (
        tags_with_counts_query.group_by(Tag.id).order_by(Tag.name).offset(offset).limit(limit)
    )

    result = await db.execute(tags_with_counts_query)
    rows = result.all()

    tag_responses = []
    for tag, patron_count in rows:
        tag_responses.append(
            TagResponse(
                id=tag.id,
                name=tag.name,
                color=tag.color,
                description=tag.description,
                is_custom=tag.is_custom,
                is_active=tag.is_active,
                patron_count=patron_count,
            )
        )

    return TagListResponse(tags=tag_responses, total=total)


@router.post("/tags", response_model=TagResponse, status_code=status.HTTP_201_CREATED)
@limiter.limit("30/minute")
async def create_tag(
    request: Request,
    tag_data: TagCreate,
    staff_user: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Create a custom tag (admin only)."""
    # Check for duplicate name
    existing = await db.execute(select(Tag).where(Tag.name.ilike(tag_data.name)))
    if existing.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="A tag with this name already exists",
        )

    # Validate color
    valid_colors = [c.value for c in TagColor]
    if tag_data.color not in valid_colors:
        tag_data.color = TagColor.BLUE.value

    tag = Tag(
        name=tag_data.name,
        color=tag_data.color,
        description=tag_data.description,
        is_custom=True,
        created_by_id=staff_user.id,
    )
    db.add(tag)
    await db.commit()
    await db.refresh(tag)

    return TagResponse(
        id=tag.id,
        name=tag.name,
        color=tag.color,
        description=tag.description,
        is_custom=tag.is_custom,
        is_active=tag.is_active,
        created_at=tag.created_at,
        patron_count=0,
    )


@router.put("/tags/{tag_id}", response_model=TagResponse)
@limiter.limit("30/minute")
async def update_tag(
    request: Request,
    tag_id: int,
    tag_data: TagUpdate,
    staff_user: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Update a tag (admin only)."""
    tag = await get_or_404(db, Tag, tag_id, "Tag not found")

    # Check for duplicate name if changing
    if tag_data.name and tag_data.name != tag.name:
        existing = await db.execute(
            select(Tag).where(Tag.name.ilike(tag_data.name), Tag.id != tag_id)
        )
        if existing.scalar_one_or_none():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="A tag with this name already exists",
            )

    update_data = tag_data.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(tag, field, value)

    await db.commit()
    await db.refresh(tag)

    # Get patron count
    count_result = await db.execute(
        select(func.count(PatronTag.id)).where(PatronTag.tag_id == tag.id)
    )
    patron_count = count_result.scalar() or 0

    return TagResponse(
        id=tag.id,
        name=tag.name,
        color=tag.color,
        description=tag.description,
        is_custom=tag.is_custom,
        is_active=tag.is_active,
        created_at=tag.created_at,
        patron_count=patron_count,
    )


@router.delete("/tags/{tag_id}", status_code=status.HTTP_204_NO_CONTENT)
@limiter.limit("10/minute")
async def delete_tag(
    request: Request,
    tag_id: int,
    staff_user: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Delete a custom tag (admin only). System tags cannot be deleted."""
    tag = await get_or_404(db, Tag, tag_id, "Tag not found")

    if not tag.is_custom:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="System tags cannot be deleted",
        )

    await db.delete(tag)
    await db.commit()


@router.post("/tags/seed", response_model=TagListResponse)
async def seed_system_tags(
    staff_user: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Seed system tags if they don't exist (admin only)."""
    created_tags = []

    for tag_data in SYSTEM_TAGS:
        existing = await db.execute(select(Tag).where(Tag.name == tag_data["name"]))
        if not existing.scalar_one_or_none():
            tag = Tag(**tag_data)
            db.add(tag)
            created_tags.append(tag)

    await db.commit()

    # Refresh and return all system tags
    result = await db.execute(select(Tag).where(Tag.is_custom == False).order_by(Tag.name))
    tags = result.scalars().all()

    tag_responses = []
    for tag in tags:
        count_result = await db.execute(
            select(func.count(PatronTag.id)).where(PatronTag.tag_id == tag.id)
        )
        patron_count = count_result.scalar() or 0
        tag_responses.append(
            TagResponse(
                id=tag.id,
                name=tag.name,
                color=tag.color,
                description=tag.description,
                is_custom=tag.is_custom,
                is_active=tag.is_active,
                patron_count=patron_count,
            )
        )

    return TagListResponse(tags=tag_responses, total=len(tag_responses))


# Keep extracted route groups at the end to preserve FastAPI match order.
router.include_router(tag_assignment_router)
router.include_router(group_router)
router.include_router(member_router)
router.include_router(feature_router)
