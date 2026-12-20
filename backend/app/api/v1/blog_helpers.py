# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Helpers shared by the blog route modules: preview-link signing, slugs, tag/co-author sync, response builders."""

import base64
import hashlib
import hmac
import re
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import (
    HTTPException,
    Request,
)
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.blog import (
    BlogPost,
    BlogPostTag,
    BlogTag,
)
from app.models.user import User
from app.schemas.blog import (
    BlogAuthorSummary,
    BlogPostListItem,
    BlogPostResponse,
    TagResponse,
)
from app.core.config import get_settings
from app.core.rate_limit import client_ip


def _extract_client_ip(request: Request) -> str:
    # Shared helper (CF-Connecting-IP -> X-Real-IP -> peer). Keeps the
    # view-count dedup key on the real client instead of a spoofable
    # X-Forwarded-For entry that could be rotated to inflate view counts.
    return client_ip(request)


# ============================================================================
# Preview share-link signing (stdlib HMAC; itsdangerous not a project dep)
# ============================================================================

_PREVIEW_TOKEN_TTL_SECONDS = 7 * 24 * 60 * 60  # 7 days
_PREVIEW_TOKEN_PURPOSE = b"blog-preview-v1"


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(token: str) -> bytes:
    padding = "=" * (-len(token) % 4)
    return base64.urlsafe_b64decode(token + padding)


def _sign_preview_token(
    post_id: int, ttl_seconds: int = _PREVIEW_TOKEN_TTL_SECONDS
) -> tuple[str, datetime]:
    settings = get_settings()
    expires_at = datetime.now(timezone.utc) + timedelta(seconds=ttl_seconds)
    exp_unix = int(expires_at.timestamp())
    payload = f"{post_id}.{exp_unix}".encode("ascii")
    sig = hmac.new(
        settings.secret_key.encode("utf-8"),
        _PREVIEW_TOKEN_PURPOSE + b"|" + payload,
        hashlib.sha256,
    ).digest()
    token = f"{_b64url_encode(payload)}.{_b64url_encode(sig)}"
    return token, expires_at


class PreviewTokenError(Exception):
    pass


class PreviewTokenExpired(PreviewTokenError):
    pass


class PreviewTokenInvalid(PreviewTokenError):
    pass


def _verify_preview_token(token: str) -> int:
    settings = get_settings()
    if not token or "." not in token:
        raise PreviewTokenInvalid("malformed token")
    try:
        payload_b64, sig_b64 = token.split(".", 1)
        payload = _b64url_decode(payload_b64)
        provided_sig = _b64url_decode(sig_b64)
    except (ValueError, base64.binascii.Error):
        raise PreviewTokenInvalid("malformed token") from None
    expected_sig = hmac.new(
        settings.secret_key.encode("utf-8"),
        _PREVIEW_TOKEN_PURPOSE + b"|" + payload,
        hashlib.sha256,
    ).digest()
    if not secrets.compare_digest(expected_sig, provided_sig):
        raise PreviewTokenInvalid("bad signature")
    try:
        post_id_str, exp_str = payload.decode("ascii").split(".", 1)
        post_id = int(post_id_str)
        exp_unix = int(exp_str)
    except (ValueError, UnicodeDecodeError):
        raise PreviewTokenInvalid("malformed payload") from None
    if datetime.now(timezone.utc).timestamp() > exp_unix:
        raise PreviewTokenExpired("token expired")
    return post_id


class PreviewLinkResponse(BaseModel):
    url: str
    expires_at: datetime


def slugify(text: str) -> str:
    text = text.lower().strip()
    text = re.sub(r"[^\w\s-]", "", text)
    text = re.sub(r"[\s_]+", "-", text)
    text = re.sub(r"-+", "-", text)
    return text.strip("-")


# ============================================================================
# Helpers
# ============================================================================


async def _sync_tags(db: AsyncSession, post: BlogPost, tag_names: list[str]):
    post.tags = []
    for name in tag_names:
        name = name.strip()
        if not name:
            continue
        tag_slug = slugify(name)
        result = await db.execute(select(BlogTag).where(BlogTag.slug == tag_slug))
        tag = result.scalar_one_or_none()
        if not tag:
            tag = BlogTag(name=name, slug=tag_slug)
            db.add(tag)
            await db.flush()
        post.tags.append(tag)


async def _sync_co_authors(
    db: AsyncSession,
    post: BlogPost,
    co_author_ids: list[int] | None,
    primary_author_id: int | None,
) -> None:
    ids = list(dict.fromkeys(co_author_ids or []))  # dedupe, preserve order
    if primary_author_id is not None:
        ids = [i for i in ids if i != primary_author_id]
    if not ids:
        post.co_authors = []
        return
    result = await db.execute(select(User).where(User.id.in_(ids)))
    users = list(result.scalars().all())
    found_ids = {u.id for u in users}
    missing = [i for i in ids if i not in found_ids]
    if missing:
        raise HTTPException(
            status_code=400,
            detail=f"co_author_ids not found: {missing}",
        )
    # Preserve caller-supplied ordering
    by_id = {u.id: u for u in users}
    post.co_authors = [by_id[i] for i in ids]


async def _cleanup_orphan_tags(db: AsyncSession):
    orphan_query = (
        select(BlogTag)
        .outerjoin(BlogPostTag)
        .group_by(BlogTag.id)
        .having(func.count(BlogPostTag.post_id) == 0)
    )
    result = await db.execute(orphan_query)
    orphans = result.scalars().all()
    for tag in orphans:
        await db.delete(tag)
    if orphans:
        await db.commit()


def _user_to_author_summary(user: User | None) -> BlogAuthorSummary | None:
    if user is None:
        return None
    role = user.staff_role or (user.role.value if hasattr(user.role, "value") else user.role)
    return BlogAuthorSummary(id=user.id, full_name=user.full_name, role=role)


def _compute_byline(post: BlogPost) -> str:
    if post.author is not None:
        name = post.author.full_name
        role = post.author.staff_role or (
            post.author.role.value if hasattr(post.author.role, "value") else post.author.role
        )
        return f"{name}, {role}" if role else name
    if post.author_name:
        return f"{post.author_name}, {post.author_role}" if post.author_role else post.author_name
    return ""


async def _refetch_post_by_id(db: AsyncSession, post_id: int) -> BlogPost:
    result = await db.execute(
        select(BlogPost).options(selectinload(BlogPost.tags)).where(BlogPost.id == post_id)
    )
    return result.scalars().unique().one()


def _post_to_response(post: BlogPost) -> BlogPostResponse:
    return BlogPostResponse(
        id=post.id,
        title=post.title,
        slug=post.slug,
        body=post.body,
        tldr=post.tldr,
        meta_description=post.meta_description,
        featured_image=post.featured_image,
        author_name=post.author_name,
        author_role=post.author_role,
        author_id=post.author_id,
        author=_user_to_author_summary(post.author),
        co_authors=[_user_to_author_summary(u) for u in (post.co_authors or [])],
        byline=_compute_byline(post),
        status=post.status.value if hasattr(post.status, "value") else post.status,
        published_at=post.published_at,
        scheduled_at=post.scheduled_at,
        series_name=post.series_name,
        series_order=post.series_order,
        read_time_minutes=post.read_time_minutes,
        view_count=post.view_count or 0,
        created_at=post.created_at,
        updated_at=post.updated_at,
        tags=[TagResponse(id=t.id, name=t.name, slug=t.slug) for t in post.tags],
    )


def _post_to_list_item(post: BlogPost) -> BlogPostListItem:
    return BlogPostListItem(
        id=post.id,
        title=post.title,
        slug=post.slug,
        tldr=post.tldr,
        meta_description=post.meta_description,
        featured_image=post.featured_image,
        author_name=post.author_name,
        author_role=post.author_role,
        status=post.status.value if hasattr(post.status, "value") else post.status,
        published_at=post.published_at,
        scheduled_at=post.scheduled_at,
        series_name=post.series_name,
        read_time_minutes=post.read_time_minutes,
        view_count=post.view_count or 0,
        created_at=post.created_at,
        deleted_at=post.deleted_at,
        tags=[TagResponse(id=t.id, name=t.name, slug=t.slug) for t in post.tags],
    )
