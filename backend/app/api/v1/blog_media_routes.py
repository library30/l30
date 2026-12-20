# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Blog editor media routes (upload/list/delete) and bulk publish/delete."""

import os
import uuid as _uuid
from datetime import datetime, timezone

from fastapi import (
    APIRouter,
    Depends,
    File,
    HTTPException,
    UploadFile,
    status,
)
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.models.blog import (
    BlogPost,
    BlogPostStatus,
)
from app.api.v1.dependencies import require_staff
from app.core.config import get_settings

router = APIRouter()


# ----------------------------------------------------------------------------
# Media (images for the staff editor)
#
# Storage layout: <STORAGE_LOCAL_PATH>/blog/<uuid>.<ext>
# `STORAGE_LOCAL_PATH` defaults to `/app/uploads`, which is the persistent
# named volume `l30_uploads` declared on the backend service in
# docker-compose.prod.yml. Files are served back through the existing
# `/uploads/...` StaticFiles mount in app.main.
# ----------------------------------------------------------------------------

_BLOG_MEDIA_ALLOWED_MIMES = {
    "image/jpeg",
    "image/png",
    "image/gif",
    "image/webp",
}
_BLOG_MEDIA_MIME_TO_EXT = {
    "image/jpeg": "jpg",
    "image/png": "png",
    "image/gif": "gif",
    "image/webp": "webp",
}
_BLOG_MEDIA_MAX_BYTES = 5 * 1024 * 1024  # 5 MB; matches BlogFormPage.tsx


def _blog_media_dir() -> str:
    base = get_settings().storage_local_path or "/app/uploads"
    return os.path.join(base, "blog")


@router.post("/media", status_code=status.HTTP_201_CREATED)
async def upload_media(
    file: UploadFile = File(...),
    current_user=Depends(require_staff),
):
    """Upload an image for use in a blog post (staff only).

    - mime must be one of jpeg/png/gif/webp
    - size capped at 5 MB
    - written to the `l30_uploads` named volume at /app/uploads/blog/<uuid>.<ext>
    - returns `{ "url": "/uploads/blog/<filename>" }` for editor insertion
    """
    mime = (file.content_type or "").lower().split(";")[0].strip()
    if mime not in _BLOG_MEDIA_ALLOWED_MIMES:
        raise HTTPException(
            status_code=415,
            detail=f"Unsupported media type: {mime or 'unknown'}",
        )

    # Read up to limit+1 to detect oversize without buffering arbitrarily.
    data = await file.read(_BLOG_MEDIA_MAX_BYTES + 1)
    if len(data) > _BLOG_MEDIA_MAX_BYTES:
        raise HTTPException(status_code=413, detail="Image must be under 5MB")
    if not data:
        raise HTTPException(status_code=400, detail="Empty upload")

    # Verify the actual bytes match an allowed image type, not just the
    # client-supplied Content-Type header.
    from app.core.file_validation import validate_file_type

    ext = _BLOG_MEDIA_MIME_TO_EXT[mime]
    if validate_file_type(data[:16], f"upload.{ext}") is None:
        raise HTTPException(
            status_code=415,
            detail="File content does not match its declared image type",
        )

    upload_dir = _blog_media_dir()
    os.makedirs(upload_dir, exist_ok=True)
    filename = f"{_uuid.uuid4().hex}.{ext}"
    filepath = os.path.join(upload_dir, filename)
    with open(filepath, "wb") as f:
        f.write(data)

    return {"url": f"/uploads/blog/{filename}"}


@router.get("/media")
async def list_media(current_user=Depends(require_staff)):
    upload_dir = _blog_media_dir()
    if not os.path.exists(upload_dir):
        return []
    files = []
    for f in sorted(
        os.listdir(upload_dir),
        key=lambda x: os.path.getmtime(os.path.join(upload_dir, x)),
        reverse=True,
    ):
        filepath = os.path.join(upload_dir, f)
        if os.path.isfile(filepath):
            stat = os.stat(filepath)
            files.append(
                {
                    "filename": f,
                    "url": f"/uploads/blog/{f}",
                    "size": stat.st_size,
                    "uploaded_at": stat.st_mtime,
                }
            )
    return files


@router.delete("/media/{filename}")
async def delete_media(filename: str, current_user=Depends(require_staff)):
    # Block path traversal — `filename` must be a bare basename.
    if "/" in filename or "\\" in filename or filename in {"", ".", ".."}:
        raise HTTPException(400, "Invalid filename")
    filepath = os.path.join(_blog_media_dir(), filename)
    if not os.path.isfile(filepath):
        raise HTTPException(404, "File not found")
    os.remove(filepath)
    return {"message": "Deleted"}


@router.post("/posts/bulk/publish")
async def bulk_publish(
    post_ids: list[int], db: AsyncSession = Depends(get_db), current_user=Depends(require_staff)
):
    for pid in post_ids:
        result = await db.execute(select(BlogPost).where(BlogPost.id == pid))
        post = result.scalar_one_or_none()
        if post and post.status != BlogPostStatus.published:
            post.status = BlogPostStatus.published
            if not post.published_at:
                post.published_at = datetime.now(timezone.utc)
    await db.commit()
    return {"published": len(post_ids)}


@router.post("/posts/bulk/delete")
async def bulk_delete(
    post_ids: list[int], db: AsyncSession = Depends(get_db), current_user=Depends(require_staff)
):
    """Soft-delete the given post IDs. Returns the actual number of rows that
    transitioned from not-deleted to deleted (silent skips for missing IDs
    or already-deleted rows)."""
    now = datetime.now(timezone.utc)
    deleted = 0
    for pid in post_ids:
        result = await db.execute(
            select(BlogPost).where(BlogPost.id == pid, BlogPost.deleted_at.is_(None))
        )
        post = result.scalar_one_or_none()
        if post:
            post.deleted_at = now
            deleted += 1
    await db.commit()
    return {"deleted": deleted, "requested": len(post_ids)}
    return {"deleted": len(post_ids)}
