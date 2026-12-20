# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Blog post version history routes."""

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
)
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.database import get_db
from app.models.blog import (
    BlogPost,
    BlogPostVersion,
)
from app.schemas.blog import (
    BlogPostResponse,
    BlogPostVersionListItem,
    BlogPostVersionResponse,
)
from app.api.v1.dependencies import require_staff
from .blog_helpers import _post_to_response, _refetch_post_by_id

router = APIRouter()


# ============================================================================
# Version History Endpoints
# ============================================================================


@router.get("/posts/{post_id}/versions", response_model=list[BlogPostVersionListItem])
async def list_versions(
    post_id: int,
    db: AsyncSession = Depends(get_db),
    current_user=Depends(require_staff),
):
    post = await db.execute(select(BlogPost).where(BlogPost.id == post_id))
    if not post.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Post not found")

    query = (
        select(BlogPostVersion)
        .where(BlogPostVersion.post_id == post_id)
        .order_by(BlogPostVersion.version_number.desc())
    )
    result = await db.execute(query)
    versions = result.scalars().all()
    return [
        BlogPostVersionListItem(
            id=v.id,
            version_number=v.version_number,
            title=v.title,
            created_at=v.created_at,
            created_by=v.created_by,
        )
        for v in versions
    ]


@router.get("/posts/{post_id}/versions/{version_id}", response_model=BlogPostVersionResponse)
async def get_version(
    post_id: int,
    version_id: int,
    db: AsyncSession = Depends(get_db),
    current_user=Depends(require_staff),
):
    query = select(BlogPostVersion).where(
        BlogPostVersion.id == version_id,
        BlogPostVersion.post_id == post_id,
    )
    result = await db.execute(query)
    version = result.scalar_one_or_none()
    if not version:
        raise HTTPException(status_code=404, detail="Version not found")
    return BlogPostVersionResponse(
        id=version.id,
        version_number=version.version_number,
        title=version.title,
        body=version.body,
        tldr=version.tldr,
        created_at=version.created_at,
        created_by=version.created_by,
    )


@router.put("/posts/{post_id}/versions/{version_id}/restore", response_model=BlogPostResponse)
async def restore_version(
    post_id: int,
    version_id: int,
    db: AsyncSession = Depends(get_db),
    current_user=Depends(require_staff),
):
    post_query = select(BlogPost).options(selectinload(BlogPost.tags)).where(BlogPost.id == post_id)
    result = await db.execute(post_query)
    post = result.scalars().unique().one_or_none()
    if not post:
        raise HTTPException(status_code=404, detail="Post not found")

    version_query = select(BlogPostVersion).where(
        BlogPostVersion.id == version_id,
        BlogPostVersion.post_id == post_id,
    )
    version_result = await db.execute(version_query)
    version = version_result.scalar_one_or_none()
    if not version:
        raise HTTPException(status_code=404, detail="Version not found")

    # Save current state as a new version before restoring
    version_count = await db.execute(select(func.count()).where(BlogPostVersion.post_id == post_id))
    next_version = version_count.scalar() + 1
    snapshot = BlogPostVersion(
        post_id=post_id,
        title=post.title,
        body=post.body,
        tldr=post.tldr,
        version_number=next_version,
        created_by=current_user.full_name if hasattr(current_user, "full_name") else None,
    )
    db.add(snapshot)

    # Restore fields from the selected version
    post.title = version.title
    post.body = version.body
    post.tldr = version.tldr
    post.read_time_minutes = post.calculate_read_time()

    await db.commit()
    post = await _refetch_post_by_id(db, post.id)
    return _post_to_response(post)
