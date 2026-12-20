# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Blog staff/admin routes: analytics and the admin post list/detail."""

from datetime import datetime, timedelta, timezone

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Query,
)
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.database import get_db
from app.models.blog import (
    BlogPost,
    BlogPostStatus,
    BlogPostView,
)
from app.schemas.blog import (
    BlogPostListResponse,
    BlogPostResponse,
)
from app.api.v1.dependencies import require_staff
from .blog_helpers import _post_to_list_item, _post_to_response

router = APIRouter()


# ============================================================================
# Staff/Admin Endpoints
# ============================================================================


@router.get("/analytics")
async def get_analytics(
    days: int = Query(30, ge=1, le=365),
    db: AsyncSession = Depends(get_db),
    current_user=Depends(require_staff),
):
    """Get blog analytics for staff dashboard."""
    now = datetime.now(timezone.utc)

    total_views_result = await db.execute(select(func.count(BlogPostView.id)))
    total_views = total_views_result.scalar() or 0

    total_posts_result = await db.execute(select(func.count(BlogPost.id)))
    total_posts = total_posts_result.scalar() or 0

    published_posts_result = await db.execute(
        select(func.count(BlogPost.id)).where(BlogPost.status == BlogPostStatus.published)
    )
    published_posts = published_posts_result.scalar() or 0

    views_7d_result = await db.execute(
        select(func.count(BlogPostView.id)).where(BlogPostView.viewed_at > now - timedelta(days=7))
    )
    views_7d = views_7d_result.scalar() or 0

    views_30d_result = await db.execute(
        select(func.count(BlogPostView.id)).where(BlogPostView.viewed_at > now - timedelta(days=30))
    )
    views_30d = views_30d_result.scalar() or 0

    top_posts_result = await db.execute(
        select(BlogPost.id, BlogPost.title, BlogPost.slug, BlogPost.view_count)
        .where(BlogPost.status == BlogPostStatus.published)
        .order_by(BlogPost.view_count.desc())
        .limit(10)
    )
    top_posts = [
        {"id": r.id, "title": r.title, "slug": r.slug, "view_count": r.view_count}
        for r in top_posts_result
    ]

    views_by_day_result = await db.execute(
        select(
            func.date(BlogPostView.viewed_at).label("date"),
            func.count(BlogPostView.id).label("count"),
        )
        .where(BlogPostView.viewed_at > now - timedelta(days=days))
        .group_by(func.date(BlogPostView.viewed_at))
        .order_by(func.date(BlogPostView.viewed_at))
    )
    views_by_day = [{"date": str(r.date), "count": r.count} for r in views_by_day_result]

    return {
        "total_views": total_views,
        "total_posts": total_posts,
        "published_posts": published_posts,
        "views_last_7_days": views_7d,
        "views_last_30_days": views_30d,
        "top_posts": top_posts,
        "views_by_day": views_by_day,
    }


@router.get("/posts/admin", response_model=BlogPostListResponse)
async def list_posts_admin(
    status_filter: str | None = Query(None, alias="status"),
    q: str | None = Query(None),
    page: int = Query(1, ge=1),
    per_page: int = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    current_user=Depends(require_staff),
):
    """List all posts including drafts (staff only)."""
    base_query = select(BlogPost)
    count_query = select(func.count(BlogPost.id))
    order_col = BlogPost.created_at.desc()

    if status_filter == "trash":
        # Trash view: only soft-deleted, ordered by deletion time.
        base_query = base_query.where(BlogPost.deleted_at.is_not(None))
        count_query = count_query.where(BlogPost.deleted_at.is_not(None))
        order_col = BlogPost.deleted_at.desc()
    elif status_filter:
        try:
            status_enum = BlogPostStatus(status_filter)
        except ValueError:
            raise HTTPException(
                status_code=400, detail=f"Invalid status: {status_filter}"
            ) from None
        base_query = base_query.where(BlogPost.status == status_enum, BlogPost.deleted_at.is_(None))
        count_query = count_query.where(
            BlogPost.status == status_enum, BlogPost.deleted_at.is_(None)
        )
    else:
        base_query = base_query.where(BlogPost.deleted_at.is_(None))
        count_query = count_query.where(BlogPost.deleted_at.is_(None))

    if q:
        search = f"%{q}%"
        base_query = base_query.where(BlogPost.title.ilike(search))
        count_query = count_query.where(BlogPost.title.ilike(search))

    total_result = await db.execute(count_query)
    total = total_result.scalar() or 0

    offset = (page - 1) * per_page
    query = (
        base_query.options(selectinload(BlogPost.tags))
        .order_by(order_col)
        .offset(offset)
        .limit(per_page)
    )
    result = await db.execute(query)
    posts = result.scalars().unique().all()

    # Global counts (unaffected by filters) for the staff dashboard header
    draft_result = await db.execute(
        select(func.count(BlogPost.id)).where(
            BlogPost.status == BlogPostStatus.draft, BlogPost.deleted_at.is_(None)
        )
    )
    published_result = await db.execute(
        select(func.count(BlogPost.id)).where(
            BlogPost.status == BlogPostStatus.published, BlogPost.deleted_at.is_(None)
        )
    )
    scheduled_result = await db.execute(
        select(func.count(BlogPost.id)).where(
            BlogPost.status == BlogPostStatus.scheduled, BlogPost.deleted_at.is_(None)
        )
    )

    return BlogPostListResponse(
        items=[_post_to_list_item(p) for p in posts],
        total=total,
        page=page,
        per_page=per_page,
        draft_count=draft_result.scalar() or 0,
        published_count=published_result.scalar() or 0,
        scheduled_count=scheduled_result.scalar() or 0,
    )


@router.get("/posts/admin/{post_id}", response_model=BlogPostResponse)
async def get_admin_post(
    post_id: int,
    db: AsyncSession = Depends(get_db),
    current_user=Depends(require_staff),
):
    """Get a single post by ID (including drafts) for staff editing."""
    result = await db.execute(
        select(BlogPost).options(selectinload(BlogPost.tags)).where(BlogPost.id == post_id)
    )
    post = result.scalar_one_or_none()
    if not post:
        raise HTTPException(status_code=404, detail="Post not found")
    return _post_to_response(post)
