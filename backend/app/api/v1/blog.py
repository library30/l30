# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
from datetime import datetime, timezone
from xml.etree.ElementTree import Element, SubElement, tostring

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Query,
    Request,
    Response,
)
from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.database import get_db
from app.models.blog import (
    BlogPost,
    BlogPostStatus,
    BlogPostTag,
    BlogTag,
)
from app.schemas.blog import (
    BlogPostListItem,
    BlogPostListResponse,
    TagResponse,
)
from app.core.config import get_settings
from .blog_helpers import _post_to_list_item
from .blog_helpers import _extract_client_ip, _sign_preview_token  # noqa: F401 (tests import these from here)
from .blog_admin_routes import router as admin_router
from .blog_post_routes import router as post_router
from .blog_version_routes import router as version_router
from .blog_media_routes import router as media_router

router = APIRouter(prefix="/blog", tags=["blog"])


# ============================================================================
# Public Endpoints
# ============================================================================


@router.get("/posts", response_model=BlogPostListResponse)
async def list_posts(
    tag: str | None = Query(None, description="Filter by tag slug"),
    q: str | None = Query(None, description="Search title and body"),
    page: int = Query(1, ge=1),
    per_page: int = Query(12, ge=1, le=50),
    db: AsyncSession = Depends(get_db),
):
    """List published blog posts, newest first.

    Note: scheduled-post promotion (scheduled → published) lives in the
    `publish_scheduled_blog_posts` APScheduler job (runs every minute) — this
    read path no longer writes, removing the prior write-amplification on
    anonymous list traffic.
    """
    base_query = select(BlogPost).where(
        BlogPost.status == BlogPostStatus.published,
        BlogPost.deleted_at.is_(None),
    )
    count_query = select(func.count(BlogPost.id)).where(
        BlogPost.status == BlogPostStatus.published,
        BlogPost.deleted_at.is_(None),
    )

    if tag:
        base_query = base_query.join(BlogPostTag).join(BlogTag).where(BlogTag.slug == tag)
        count_query = count_query.join(BlogPostTag).join(BlogTag).where(BlogTag.slug == tag)

    if q:
        search = f"%{q}%"
        base_query = base_query.where(BlogPost.title.ilike(search) | BlogPost.body.ilike(search))
        count_query = count_query.where(BlogPost.title.ilike(search) | BlogPost.body.ilike(search))

    total_result = await db.execute(count_query)
    total = total_result.scalar() or 0

    offset = (page - 1) * per_page
    query = (
        base_query.options(selectinload(BlogPost.tags))
        .order_by(BlogPost.published_at.desc())
        .offset(offset)
        .limit(per_page)
    )
    result = await db.execute(query)
    posts = result.scalars().unique().all()

    return BlogPostListResponse(
        items=[_post_to_list_item(p) for p in posts],
        total=total,
        page=page,
        per_page=per_page,
    )


@router.get("/tags", response_model=list[TagResponse])
async def list_tags(db: AsyncSession = Depends(get_db)):
    """List all tags with published post counts."""
    query = (
        select(BlogTag, func.count(BlogPost.id).label("post_count"))
        .join(BlogPostTag, BlogTag.id == BlogPostTag.tag_id)
        .join(
            BlogPost,
            and_(
                BlogPostTag.post_id == BlogPost.id,
                BlogPost.status == BlogPostStatus.published,
                BlogPost.deleted_at.is_(None),
            ),
        )
        .group_by(BlogTag.id)
        .order_by(BlogTag.name)
    )
    result = await db.execute(query)
    rows = result.all()
    return [
        TagResponse(id=tag.id, name=tag.name, slug=tag.slug, post_count=count)
        for tag, count in rows
    ]


@router.get("/series/{series_name}", response_model=list[BlogPostListItem])
async def get_series(series_name: str, db: AsyncSession = Depends(get_db)):
    """Get all published posts in a series, ordered."""
    query = (
        select(BlogPost)
        .options(selectinload(BlogPost.tags))
        .where(
            and_(
                BlogPost.series_name == series_name,
                BlogPost.status == BlogPostStatus.published,
                BlogPost.deleted_at.is_(None),
            )
        )
        .order_by(BlogPost.series_order.asc())
    )
    result = await db.execute(query)
    posts = result.scalars().unique().all()
    if not posts:
        raise HTTPException(status_code=404, detail="Series not found")
    return [_post_to_list_item(p) for p in posts]


@router.get("/sitemap.xml")
async def get_sitemap(db: AsyncSession = Depends(get_db)):
    site_url = get_settings().frontend_url.rstrip("/")
    query = (
        select(BlogPost)
        .where(BlogPost.status == BlogPostStatus.published, BlogPost.deleted_at.is_(None))
        .order_by(BlogPost.published_at.desc())
    )
    result = await db.execute(query)
    posts = result.scalars().all()
    urlset = Element("urlset", xmlns="http://www.sitemaps.org/schemas/sitemap/0.9")
    url = SubElement(urlset, "url")
    SubElement(url, "loc").text = f"{site_url}/blog"
    SubElement(url, "changefreq").text = "daily"
    SubElement(url, "priority").text = "0.8"
    for post in posts:
        url = SubElement(urlset, "url")
        SubElement(url, "loc").text = f"{site_url}/blog/{post.slug}"
        if post.updated_at or post.published_at:
            SubElement(url, "lastmod").text = (post.updated_at or post.published_at).strftime(
                "%Y-%m-%d"
            )
        SubElement(url, "changefreq").text = "monthly"
        SubElement(url, "priority").text = "0.6"
    xml_bytes = tostring(urlset, encoding="unicode", xml_declaration=True)
    return Response(content=xml_bytes, media_type="application/xml")


@router.get("/feed")
async def get_feed(request: Request, db: AsyncSession = Depends(get_db)):
    """Atom XML feed of 20 most recent published posts."""
    site_url = get_settings().frontend_url.rstrip("/")
    api_url = str(request.base_url).rstrip("/")
    # Scheduled-post promotion lives in publish_scheduled_blog_posts (APScheduler,
    # every minute) — the feed read path no longer writes.
    query = (
        select(BlogPost)
        .where(BlogPost.status == BlogPostStatus.published, BlogPost.deleted_at.is_(None))
        .order_by(BlogPost.published_at.desc())
        .limit(20)
    )
    result = await db.execute(query)
    posts = result.scalars().all()

    settings = get_settings()
    xml_bytes = _build_atom_feed(
        posts,
        feed_title=f"{settings.library_name} Blog",
        feed_id=f"{site_url}/blog",
        site_link=f"{site_url}/blog",
        self_link=f"{api_url}/api/v1/blog/feed",
        site_url=site_url,
    )
    return Response(content=xml_bytes, media_type="application/atom+xml")


@router.get("/feed/tag/{tag_slug}")
async def get_tag_feed(tag_slug: str, request: Request, db: AsyncSession = Depends(get_db)):
    """Atom XML feed of 20 most recent published posts for a given tag."""
    tag_result = await db.execute(select(BlogTag).where(BlogTag.slug == tag_slug))
    tag = tag_result.scalar_one_or_none()
    if not tag:
        raise HTTPException(status_code=404, detail="Tag not found")

    settings = get_settings()
    site_url = settings.frontend_url.rstrip("/")
    api_url = str(request.base_url).rstrip("/")

    # Auto-publish any scheduled posts whose time has arrived
    now = datetime.now(timezone.utc)
    scheduled_result = await db.execute(
        select(BlogPost)
        .where(
            BlogPost.status == BlogPostStatus.scheduled,
            BlogPost.scheduled_at <= now,
        )
        .with_for_update(skip_locked=True)
    )
    for post in scheduled_result.scalars().all():
        post.status = BlogPostStatus.published
        if not post.published_at:
            post.published_at = post.scheduled_at
    await db.commit()

    query = (
        select(BlogPost)
        .where(
            BlogPost.status == BlogPostStatus.published,
            BlogPost.tags.any(BlogTag.slug == tag_slug),
        )
        .order_by(BlogPost.published_at.desc())
        .limit(20)
    )
    result = await db.execute(query)
    posts = result.scalars().all()

    xml_bytes = _build_atom_feed(
        posts,
        feed_title=f"{settings.library_name} Blog — #{tag.name}",
        feed_id=f"{site_url}/blog?tag={tag.slug}",
        site_link=f"{site_url}/blog?tag={tag.slug}",
        self_link=f"{api_url}/api/v1/blog/feed/tag/{tag.slug}",
        site_url=site_url,
    )
    return Response(content=xml_bytes, media_type="application/atom+xml")


# Sentinel tokens to inject CDATA in entry content. ElementTree escapes any
# raw `<![CDATA[...]]>` placed in element text, so we substitute these tokens
# in the serialized XML string after `tostring()`.
_CDATA_OPEN = "\x00CDATA_OPEN\x00"
_CDATA_CLOSE = "\x00CDATA_CLOSE\x00"


def _build_atom_feed(
    posts,
    *,
    feed_title: str,
    feed_id: str,
    site_link: str,
    self_link: str,
    site_url: str,
) -> str:
    feed = Element("feed", xmlns="http://www.w3.org/2005/Atom")
    SubElement(feed, "title").text = feed_title
    SubElement(feed, "id").text = feed_id
    SubElement(feed, "link", href=site_link)
    SubElement(feed, "link", rel="self", href=self_link)

    if posts:
        SubElement(feed, "updated").text = (
            posts[0].published_at.isoformat() if posts[0].published_at else ""
        )

    for post in posts:
        entry = SubElement(feed, "entry")
        SubElement(entry, "title").text = post.title
        SubElement(entry, "id").text = f"{site_url}/blog/{post.slug}"
        SubElement(entry, "link", href=f"{site_url}/blog/{post.slug}")
        SubElement(entry, "published").text = (
            post.published_at.isoformat() if post.published_at else ""
        )
        SubElement(entry, "updated").text = (
            post.updated_at or post.published_at or post.created_at
        ).isoformat()
        author = SubElement(entry, "author")
        SubElement(author, "name").text = post.author_name
        if post.tldr:
            SubElement(entry, "summary").text = post.tldr
        # type="html" with the body wrapped in CDATA. Sanitization (bleach/nh3)
        # is not yet in place; until it ships, callers should treat content as
        # trusted-staff HTML.
        content = SubElement(entry, "content", type="html")
        content.text = f"{_CDATA_OPEN}{post.body or ''}{_CDATA_CLOSE}"

    xml_str = tostring(feed, encoding="unicode", xml_declaration=True)
    # Substitute sentinel tokens with real CDATA delimiters. ElementTree has
    # escaped any literal `<`/`>`/`&` inside the body, so we restore the body
    # bytes too by unescaping the CDATA-wrapped span.
    return _restore_cdata_sections(xml_str)


def _restore_cdata_sections(xml_str: str) -> str:
    out_parts: list[str] = []
    remaining = xml_str
    while True:
        open_idx = remaining.find(_CDATA_OPEN)
        if open_idx == -1:
            out_parts.append(remaining)
            break
        close_idx = remaining.find(_CDATA_CLOSE, open_idx + len(_CDATA_OPEN))
        if close_idx == -1:
            out_parts.append(remaining)
            break
        out_parts.append(remaining[:open_idx])
        inner_escaped = remaining[open_idx + len(_CDATA_OPEN) : close_idx]
        inner = (
            inner_escaped.replace("&lt;", "<")
            .replace("&gt;", ">")
            .replace("&quot;", '"')
            .replace("&apos;", "'")
            .replace("&amp;", "&")
        )
        # Defense in depth: a literal `]]>` inside the body would close the
        # CDATA section early. Split it across two sections.
        inner = inner.replace("]]>", "]]]]><![CDATA[>")
        out_parts.append(f"<![CDATA[{inner}]]>")
        remaining = remaining[close_idx + len(_CDATA_CLOSE) :]
    return "".join(out_parts)


# NOTE: /posts/admin must be registered before /posts/{slug} to avoid
# FastAPI treating "admin" as a slug parameter.


# Keep extracted route groups at the end to preserve FastAPI match order.
router.include_router(admin_router)
router.include_router(post_router)
router.include_router(version_router)
router.include_router(media_router)
