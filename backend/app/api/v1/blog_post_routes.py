# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Blog post routes: preview links, slug detail/related, and create/update/delete/publish/schedule."""

import hashlib
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Query,
    Request,
    status,
)
from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.database import get_db
from app.models.blog import (
    BlogPost,
    BlogPostStatus,
    BlogPostTag,
    BlogPostVersion,
    BlogPostView,
)
from app.models.user import User, UserRole
from app.schemas.blog import (
    BlogPostCreate,
    BlogPostListItem,
    BlogPostResponse,
    BlogPostUpdate,
)
from app.api.v1.auth.helpers import get_optional_user
from app.api.v1.dependencies import require_staff
from app.core.config import get_settings
from .blog_helpers import (
    PreviewLinkResponse,
    PreviewTokenExpired,
    PreviewTokenInvalid,
    _extract_client_ip,
    _post_to_list_item,
    _post_to_response,
    _refetch_post_by_id,
    _sign_preview_token,
    _sync_co_authors,
    _sync_tags,
    _verify_preview_token,
    slugify,
)

router = APIRouter()


# ============================================================================
# Public Endpoints (slug-based - must come after /posts/admin)
# ============================================================================


def _is_staff_role(user: Optional[User]) -> bool:
    return user is not None and user.role in {
        UserRole.STAFF,
        UserRole.ADMIN,
        UserRole.SUPER_ADMIN,
        UserRole.DIRECTOR,
        UserRole.LEGAL,
    }


@router.get("/posts/preview/{slug}", response_model=BlogPostResponse)
async def preview_post(
    slug: str,
    sig: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
    current_user: Optional[User] = Depends(get_optional_user),
):
    """Preview a post.

    Two ways to access:
    - Staff (or higher) bearer token -- existing behavior, any status.
    - Signed share-link `sig` query param -- bypasses auth iff signature
      matches the post resolved by `slug`. Token TTL: 7 days.
    """
    query = select(BlogPost).options(selectinload(BlogPost.tags)).where(BlogPost.slug == slug)
    result = await db.execute(query)
    post = result.scalars().unique().one_or_none()

    if sig is not None:
        try:
            signed_post_id = _verify_preview_token(sig)
        except PreviewTokenExpired:
            raise HTTPException(status_code=410, detail="Preview link expired") from None
        except PreviewTokenInvalid:
            raise HTTPException(status_code=401, detail="Invalid preview link") from None
        if not post or signed_post_id != post.id:
            # Don't leak whether post exists when sig doesn't match it.
            raise HTTPException(status_code=401, detail="Invalid preview link")
        return _post_to_response(post)

    # No sig -- fall back to existing staff-auth behavior.
    if not _is_staff_role(current_user):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated",
        )
    if not post:
        raise HTTPException(status_code=404, detail="Post not found")
    return _post_to_response(post)


@router.post("/posts/{post_id}/preview-link", response_model=PreviewLinkResponse)
async def create_preview_link(
    post_id: int,
    db: AsyncSession = Depends(get_db),
    current_user=Depends(require_staff),
):
    """Generate a short-lived signed share URL for an unpublished post.

    Lets staff send drafts to external reviewers (board chairs, town counsel)
    without giving them a staff account. Token is HMAC-signed with the app
    secret_key and expires in 7 days.
    """
    result = await db.execute(select(BlogPost).where(BlogPost.id == post_id))
    post = result.scalar_one_or_none()
    if not post:
        raise HTTPException(status_code=404, detail="Post not found")
    if post.status == BlogPostStatus.published:
        raise HTTPException(
            status_code=400,
            detail="Preview share links are only for unpublished posts",
        )
    token, expires_at = _sign_preview_token(post.id)
    settings = get_settings()
    base = settings.frontend_url.rstrip("/")
    url = f"{base}/blog/preview/{post.slug}?sig={token}"
    return PreviewLinkResponse(url=url, expires_at=expires_at)


@router.get("/posts/{slug}", response_model=BlogPostResponse)
async def get_post(slug: str, request: Request, db: AsyncSession = Depends(get_db)):
    """Get a single published post by slug."""
    query = (
        select(BlogPost)
        .options(selectinload(BlogPost.tags))
        .where(
            and_(
                BlogPost.slug == slug,
                BlogPost.status == BlogPostStatus.published,
                BlogPost.deleted_at.is_(None),
            )
        )
    )
    result = await db.execute(query)
    post = result.scalars().unique().one_or_none()
    if not post:
        raise HTTPException(status_code=404, detail="Post not found")

    # Record view with 1-hour dedup per visitor.
    client_ip = _extract_client_ip(request)
    viewer_hash = hashlib.sha256(
        f"{client_ip}:{request.headers.get('user-agent', '')}".encode()
    ).hexdigest()
    one_hour_ago = datetime.now(timezone.utc) - timedelta(hours=1)
    existing = await db.execute(
        select(BlogPostView).where(
            BlogPostView.post_id == post.id,
            BlogPostView.viewer_hash == viewer_hash,
            BlogPostView.viewed_at > one_hour_ago,
        )
    )
    if not existing.scalar_one_or_none():
        db.add(BlogPostView(post_id=post.id, viewer_hash=viewer_hash))
        post.view_count = (post.view_count or 0) + 1
        await db.commit()
        post = await _refetch_post_by_id(db, post.id)

    return _post_to_response(post)


@router.get("/posts/{slug}/related", response_model=list[BlogPostListItem])
async def get_related_posts(slug: str, db: AsyncSession = Depends(get_db)):
    """Get 3-5 published posts with the most tag overlap."""
    post_query = (
        select(BlogPost)
        .options(selectinload(BlogPost.tags))
        .where(
            and_(
                BlogPost.slug == slug,
                BlogPost.status == BlogPostStatus.published,
                BlogPost.deleted_at.is_(None),
            )
        )
    )
    result = await db.execute(post_query)
    post = result.scalars().unique().one_or_none()
    if not post:
        raise HTTPException(status_code=404, detail="Post not found")

    tag_ids = [t.id for t in post.tags]
    if not tag_ids:
        return []

    query = (
        select(BlogPost, func.count(BlogPostTag.tag_id).label("overlap"))
        .join(BlogPostTag)
        .where(
            and_(
                BlogPostTag.tag_id.in_(tag_ids),
                BlogPost.id != post.id,
                BlogPost.status == BlogPostStatus.published,
                BlogPost.deleted_at.is_(None),
            )
        )
        .group_by(BlogPost.id)
        .order_by(func.count(BlogPostTag.tag_id).desc())
        .limit(5)
    )
    result = await db.execute(query)
    rows = result.all()

    if not rows:
        return []
    related_ids = [r[0].id for r in rows]
    reload_query = (
        select(BlogPost).options(selectinload(BlogPost.tags)).where(BlogPost.id.in_(related_ids))
    )
    reload_result = await db.execute(reload_query)
    related_posts = reload_result.scalars().unique().all()

    id_order = {rid: i for i, rid in enumerate(related_ids)}
    related_posts = sorted(related_posts, key=lambda p: id_order.get(p.id, 0))

    return [_post_to_list_item(p) for p in related_posts]


@router.post("/posts", response_model=BlogPostResponse, status_code=status.HTTP_201_CREATED)
async def create_post(
    post_in: BlogPostCreate,
    db: AsyncSession = Depends(get_db),
    current_user=Depends(require_staff),
):
    """Create a new blog post (staff only)."""
    user_provided_slug = bool((post_in.slug or "").strip())
    base_slug = (post_in.slug or "").strip() or slugify(post_in.title) or "post"
    slug = base_slug
    suffix = 2
    while True:
        existing = await db.execute(select(BlogPost).where(BlogPost.slug == slug))
        if not existing.scalar_one_or_none():
            break
        if user_provided_slug:
            raise HTTPException(status_code=400, detail="Slug already exists")
        slug = f"{base_slug}-{suffix}"
        suffix += 1

    # Resolve author_id: explicit > current_user fallback.
    author_id = post_in.author_id if post_in.author_id is not None else current_user.id
    if author_id is not None:
        author_user = await db.get(User, author_id)
        if author_user is None:
            raise HTTPException(status_code=400, detail=f"author_id {author_id} not found")

    post = BlogPost(
        title=post_in.title,
        slug=slug,
        body=post_in.body,
        tldr=post_in.tldr,
        meta_description=post_in.meta_description,
        featured_image=post_in.featured_image,
        author_name=post_in.author_name,
        author_role=post_in.author_role,
        author_id=author_id,
        status=BlogPostStatus(post_in.status),
        series_name=post_in.series_name,
        series_order=post_in.series_order,
    )
    post.read_time_minutes = post.calculate_read_time()

    if post_in.status == "published":
        post.published_at = datetime.now(timezone.utc)
    elif post_in.status == "scheduled" and post_in.scheduled_at:
        post.scheduled_at = post_in.scheduled_at

    await _sync_tags(db, post, post_in.tags)
    await _sync_co_authors(db, post, post_in.co_author_ids, author_id)

    db.add(post)
    await db.commit()

    # Re-SELECT with eager loads so the response doesn't hit the
    # MissingGreenlet trap when serializing onupdate-expired columns
    # (e.g. updated_at) or the just-changed `author` relationship.
    reload = await db.execute(
        select(BlogPost)
        .options(
            selectinload(BlogPost.tags),
            selectinload(BlogPost.author),
            selectinload(BlogPost.co_authors),
        )
        .where(BlogPost.id == post.id)
    )
    fresh = reload.scalar_one()
    return _post_to_response(fresh)


@router.put("/posts/{post_id}", response_model=BlogPostResponse)
async def update_post(
    post_id: int,
    post_in: BlogPostUpdate,
    db: AsyncSession = Depends(get_db),
    current_user=Depends(require_staff),
):
    """Update a blog post (staff only)."""
    query = (
        select(BlogPost)
        .options(
            selectinload(BlogPost.tags),
            selectinload(BlogPost.co_authors),
        )
        .where(BlogPost.id == post_id)
    )
    result = await db.execute(query)
    post = result.scalars().unique().one_or_none()
    if not post:
        raise HTTPException(status_code=404, detail="Post not found")

    # Save current state as a version before applying changes
    version_count = await db.execute(select(func.count()).where(BlogPostVersion.post_id == post_id))
    next_version = version_count.scalar() + 1
    version = BlogPostVersion(
        post_id=post_id,
        title=post.title,
        body=post.body,
        tldr=post.tldr,
        version_number=next_version,
        created_by=current_user.full_name if hasattr(current_user, "full_name") else None,
    )
    db.add(version)

    update_data = post_in.model_dump(exclude_unset=True)
    tags_data = update_data.pop("tags", None)
    co_author_ids = update_data.pop("co_author_ids", None)
    # author_id may legitimately be present-and-None (explicit unset)
    author_id_provided = "author_id" in update_data
    new_author_id = update_data.pop("author_id", None) if author_id_provided else None

    if "slug" in update_data and update_data["slug"] != post.slug:
        existing = await db.execute(select(BlogPost).where(BlogPost.slug == update_data["slug"]))
        if existing.scalar_one_or_none():
            raise HTTPException(status_code=400, detail="Slug already exists")

    if "status" in update_data:
        update_data["status"] = BlogPostStatus(update_data["status"])

    for field, value in update_data.items():
        setattr(post, field, value)

    if author_id_provided:
        if new_author_id is not None:
            author_user = await db.get(User, new_author_id)
            if author_user is None:
                raise HTTPException(status_code=400, detail=f"author_id {new_author_id} not found")
        post.author_id = new_author_id

    if "body" in update_data:
        post.read_time_minutes = post.calculate_read_time()

    if tags_data is not None:
        await _sync_tags(db, post, tags_data)

    if co_author_ids is not None:
        await _sync_co_authors(db, post, co_author_ids, post.author_id)

    await db.commit()

    # Re-SELECT with eager loads — see create_post above.
    # populate_existing() forces the cached instance's relationships to
    # be re-resolved against the eager-load options instead of returning
    # the stale `author` from the identity map.
    reload = await db.execute(
        select(BlogPost)
        .options(
            selectinload(BlogPost.tags),
            selectinload(BlogPost.author),
            selectinload(BlogPost.co_authors),
        )
        .where(BlogPost.id == post.id)
        .execution_options(populate_existing=True)
    )
    fresh = reload.scalar_one()
    return _post_to_response(fresh)


@router.delete("/posts/{post_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_post(
    post_id: int,
    db: AsyncSession = Depends(get_db),
    current_user=Depends(require_staff),
):
    """Soft-delete a blog post (staff only). The row stays in the DB with
    `deleted_at` set; all public read paths filter it out. A staff member can
    POST /posts/{id}/restore within the retention window to bring it back."""
    query = select(BlogPost).where(BlogPost.id == post_id, BlogPost.deleted_at.is_(None))
    result = await db.execute(query)
    post = result.scalar_one_or_none()
    if not post:
        raise HTTPException(status_code=404, detail="Post not found")

    post.deleted_at = datetime.now(timezone.utc)
    await db.commit()


@router.post("/posts/{post_id}/restore", response_model=BlogPostResponse)
async def restore_post(
    post_id: int,
    db: AsyncSession = Depends(get_db),
    current_user=Depends(require_staff),
):
    """Restore a soft-deleted blog post (staff only)."""
    query = select(BlogPost).options(selectinload(BlogPost.tags)).where(BlogPost.id == post_id)
    result = await db.execute(query)
    post = result.scalar_one_or_none()
    if not post:
        raise HTTPException(status_code=404, detail="Post not found")
    if post.deleted_at is None:
        raise HTTPException(status_code=400, detail="Post is not deleted")
    post.deleted_at = None
    await db.commit()
    # Re-fetch fresh -- after commit the post is expired and partial refresh
    # leaves other attrs lazy-loading on access (known L30 async-property landmine).
    result = await db.execute(
        select(BlogPost).options(selectinload(BlogPost.tags)).where(BlogPost.id == post_id)
    )
    post = result.scalar_one()
    return _post_to_response(post)


@router.put("/posts/{post_id}/publish", response_model=BlogPostResponse)
async def publish_post(
    post_id: int,
    db: AsyncSession = Depends(get_db),
    current_user=Depends(require_staff),
):
    """Publish a draft post (staff only)."""
    query = select(BlogPost).options(selectinload(BlogPost.tags)).where(BlogPost.id == post_id)
    result = await db.execute(query)
    post = result.scalars().unique().one_or_none()
    if not post:
        raise HTTPException(status_code=404, detail="Post not found")

    post.status = BlogPostStatus.published
    if not post.published_at:
        post.published_at = datetime.now(timezone.utc)

    await db.commit()
    post = await _refetch_post_by_id(db, post.id)

    return _post_to_response(post)


@router.put("/posts/{post_id}/unpublish", response_model=BlogPostResponse)
async def unpublish_post(
    post_id: int,
    db: AsyncSession = Depends(get_db),
    current_user=Depends(require_staff),
):
    """Unpublish a post back to draft (staff only)."""
    query = select(BlogPost).options(selectinload(BlogPost.tags)).where(BlogPost.id == post_id)
    result = await db.execute(query)
    post = result.scalars().unique().one_or_none()
    if not post:
        raise HTTPException(status_code=404, detail="Post not found")

    post.status = BlogPostStatus.draft
    await db.commit()
    post = await _refetch_post_by_id(db, post.id)

    return _post_to_response(post)


@router.put("/posts/{post_id}/schedule", response_model=BlogPostResponse)
async def schedule_post(
    post_id: int,
    scheduled_at: datetime = Query(..., description="ISO 8601 timestamp"),
    db: AsyncSession = Depends(get_db),
    current_user=Depends(require_staff),
):
    """Schedule a draft post for future publication (staff only).

    The frontend sends scheduled_at as a query param
    (PUT /posts/{id}/schedule?scheduled_at=...), so accept it that way.
    """
    query = select(BlogPost).options(selectinload(BlogPost.tags)).where(BlogPost.id == post_id)
    result = await db.execute(query)
    post = result.scalars().unique().one_or_none()
    if not post:
        raise HTTPException(status_code=404, detail="Post not found")

    if post.status != BlogPostStatus.draft:
        raise HTTPException(
            status_code=400,
            detail="Only draft posts can be scheduled",
        )

    if scheduled_at.tzinfo is None:
        # Treat naive datetimes as UTC rather than rejecting; clients sending
        # ISO strings without tz are common. Future-dated check below still
        # applies.
        scheduled_at = scheduled_at.replace(tzinfo=timezone.utc)

    if scheduled_at <= datetime.now(timezone.utc):
        raise HTTPException(
            status_code=400,
            detail="scheduled_at must be in the future",
        )

    post.status = BlogPostStatus.scheduled
    post.scheduled_at = scheduled_at

    await db.commit()
    post = await _refetch_post_by_id(db, post.id)
    return _post_to_response(post)
