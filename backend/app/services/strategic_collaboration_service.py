# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Strategic plan comments, notifications, and attachments."""

import os
import uuid
from typing import Any, Dict, List, Optional, Tuple
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from ..core.error_codes import ErrorCode
from ..core.exceptions import ResourceNotFoundError, ValidationError
from ..core.datetime_utils import utc_now
from ..models.strategic import (
    StrategicAttachment,
    StrategicComment,
    StrategicGoal,
    StrategicNotification,
)
from app.services.strategic_goal_service import get_goal_by_id


UPLOAD_DIR = os.environ.get("UPLOAD_DIR", "/tmp/uploads/strategic")


# ---------------------------------------------------------------------------
# Comment operations
# ---------------------------------------------------------------------------


async def create_comment(
    goal_id: int,
    user_id: int,
    content: str,
    parent_id: Optional[int],
    db: AsyncSession,
) -> StrategicComment:
    await get_goal_by_id(db, goal_id)

    if parent_id:
        parent_result = await db.execute(
            select(StrategicComment).where(
                StrategicComment.id == parent_id,
                StrategicComment.goal_id == goal_id,
            )
        )
        if not parent_result.scalar_one_or_none():
            raise ResourceNotFoundError(
                code=ErrorCode.RESOURCE_NOT_FOUND,
                message="Parent comment not found",
            )

    comment = StrategicComment(
        goal_id=goal_id,
        user_id=user_id,
        content=content,
        parent_id=parent_id,
    )
    db.add(comment)
    await db.commit()
    await db.refresh(comment)
    return comment


async def list_comments(goal_id: int, db: AsyncSession) -> List[Dict[str, Any]]:
    # Verify goal exists
    goal_result = await db.execute(select(StrategicGoal).where(StrategicGoal.id == goal_id))
    if not goal_result.scalar_one_or_none():
        raise ResourceNotFoundError(
            code=ErrorCode.RESOURCE_NOT_FOUND,
            message="Goal not found",
        )

    result = await db.execute(
        select(StrategicComment)
        .where(StrategicComment.goal_id == goal_id)
        .options(selectinload(StrategicComment.user))
        .order_by(StrategicComment.created_at)
    )
    all_comments = result.scalars().all()

    comment_map: Dict[int, dict] = {}
    for c in all_comments:
        comment_map[c.id] = {
            "id": c.id,
            "goal_id": c.goal_id,
            "user_id": c.user_id,
            "content": c.content,
            "parent_id": c.parent_id,
            "created_at": c.created_at,
            "updated_at": c.updated_at,
            "user": c.user,
            "replies": [],
        }

    root_comments: List[dict] = []
    for c in all_comments:
        if c.parent_id and c.parent_id in comment_map:
            comment_map[c.parent_id]["replies"].append(comment_map[c.id])
        else:
            root_comments.append(comment_map[c.id])

    return root_comments


async def get_comment_by_id(
    comment_id: int, db: AsyncSession
) -> Tuple[StrategicComment, List[StrategicComment]]:
    result = await db.execute(
        select(StrategicComment)
        .where(StrategicComment.id == comment_id)
        .options(selectinload(StrategicComment.user))
    )
    comment = result.scalar_one_or_none()
    if not comment:
        raise ResourceNotFoundError(
            code=ErrorCode.RESOURCE_NOT_FOUND,
            message="Comment not found",
        )

    replies_result = await db.execute(
        select(StrategicComment)
        .where(StrategicComment.parent_id == comment_id)
        .options(selectinload(StrategicComment.user))
        .order_by(StrategicComment.created_at)
    )
    replies = list(replies_result.scalars().all())
    return comment, replies


async def update_comment(
    comment_id: int, content: str, user_id: int, db: AsyncSession
) -> StrategicComment:
    result = await db.execute(
        select(StrategicComment)
        .where(StrategicComment.id == comment_id)
        .options(selectinload(StrategicComment.user))
    )
    comment = result.scalar_one_or_none()
    if not comment:
        raise ResourceNotFoundError(
            code=ErrorCode.RESOURCE_NOT_FOUND,
            message="Comment not found",
        )

    if comment.user_id != user_id:
        raise ValidationError(
            code=ErrorCode.INVALID_PARAMETER,
            message="Only the comment owner can update this comment",
        )

    comment.content = content
    comment.updated_at = utc_now()
    await db.commit()
    await db.refresh(comment)
    return comment


async def delete_comment(comment_id: int, user_id: int, is_admin: bool, db: AsyncSession) -> None:
    result = await db.execute(select(StrategicComment).where(StrategicComment.id == comment_id))
    comment = result.scalar_one_or_none()
    if not comment:
        raise ResourceNotFoundError(
            code=ErrorCode.RESOURCE_NOT_FOUND,
            message="Comment not found",
        )

    if comment.user_id != user_id and not is_admin:
        raise ValidationError(
            code=ErrorCode.INVALID_PARAMETER,
            message="Only the comment owner or admin can delete this comment",
        )

    await db.delete(comment)
    await db.commit()


# ---------------------------------------------------------------------------
# Notification operations
# ---------------------------------------------------------------------------


async def list_notifications(
    user_id: int,
    db: AsyncSession,
    *,
    page: int = 1,
    per_page: int = 20,
    unread_only: bool = False,
) -> List[StrategicNotification]:
    query = select(StrategicNotification).where(StrategicNotification.user_id == user_id)
    if unread_only:
        query = query.where(StrategicNotification.is_read == False)  # noqa: E712

    offset = (page - 1) * per_page
    query = query.order_by(StrategicNotification.created_at.desc()).offset(offset).limit(per_page)
    result = await db.execute(query)
    return list(result.scalars().all())


async def mark_notification_read(notification_id: int, user_id: int, db: AsyncSession) -> None:
    result = await db.execute(
        select(StrategicNotification).where(
            StrategicNotification.id == notification_id,
            StrategicNotification.user_id == user_id,
        )
    )
    notification = result.scalar_one_or_none()
    if not notification:
        raise ResourceNotFoundError(
            code=ErrorCode.RESOURCE_NOT_FOUND,
            message="Notification not found",
        )
    notification.is_read = True
    await db.commit()


async def mark_all_notifications_read(user_id: int, db: AsyncSession) -> int:
    result = await db.execute(
        select(StrategicNotification).where(
            StrategicNotification.user_id == user_id,
            StrategicNotification.is_read == False,  # noqa: E712
        )
    )
    notifications = result.scalars().all()
    count = 0
    for n in notifications:
        n.is_read = True
        count += 1
    await db.commit()
    return count


async def get_unread_notification_count(user_id: int, db: AsyncSession) -> int:
    result = await db.execute(
        select(func.count(StrategicNotification.id)).where(
            StrategicNotification.user_id == user_id,
            StrategicNotification.is_read == False,  # noqa: E712
        )
    )
    return result.scalar() or 0


# ---------------------------------------------------------------------------
# Attachment operations
# ---------------------------------------------------------------------------


async def upload_attachment(
    goal_id: int,
    filename: Optional[str],
    content_type: Optional[str],
    content: bytes,
    user_id: int,
    db: AsyncSession,
) -> StrategicAttachment:
    # Verify goal exists
    goal_result = await db.execute(select(StrategicGoal).where(StrategicGoal.id == goal_id))
    if not goal_result.scalar_one_or_none():
        raise ResourceNotFoundError(
            code=ErrorCode.RESOURCE_NOT_FOUND,
            message="Goal not found",
        )

    if len(content) > 10 * 1024 * 1024:
        raise ValidationError(
            code=ErrorCode.INVALID_PARAMETER,
            message="File too large. Maximum size is 10MB.",
        )

    os.makedirs(UPLOAD_DIR, exist_ok=True)

    file_ext = os.path.splitext(filename)[1] if filename else ""
    unique_filename = f"{uuid.uuid4()}{file_ext}"
    file_path = os.path.join(UPLOAD_DIR, unique_filename)

    with open(file_path, "wb") as f:
        f.write(content)

    attachment = StrategicAttachment(
        goal_id=goal_id,
        filename=filename or unique_filename,
        file_url=f"/uploads/strategic/{unique_filename}",
        file_type=content_type,
        file_size=len(content),
        uploaded_by_id=user_id,
    )
    db.add(attachment)
    await db.commit()
    await db.refresh(attachment)
    return attachment


async def list_attachments(goal_id: int, db: AsyncSession) -> List[StrategicAttachment]:
    goal_result = await db.execute(select(StrategicGoal).where(StrategicGoal.id == goal_id))
    if not goal_result.scalar_one_or_none():
        raise ResourceNotFoundError(
            code=ErrorCode.RESOURCE_NOT_FOUND,
            message="Goal not found",
        )

    result = await db.execute(
        select(StrategicAttachment)
        .where(StrategicAttachment.goal_id == goal_id)
        .order_by(StrategicAttachment.created_at.desc())
    )
    return list(result.scalars().all())


async def get_attachment_by_id(attachment_id: int, db: AsyncSession) -> StrategicAttachment:
    result = await db.execute(
        select(StrategicAttachment).where(StrategicAttachment.id == attachment_id)
    )
    attachment = result.scalar_one_or_none()
    if not attachment:
        raise ResourceNotFoundError(
            code=ErrorCode.RESOURCE_NOT_FOUND,
            message="Attachment not found",
        )
    return attachment


async def delete_attachment(attachment_id: int, db: AsyncSession) -> None:
    attachment = await get_attachment_by_id(attachment_id, db)

    try:
        file_path = os.path.join(UPLOAD_DIR, os.path.basename(attachment.file_url))
        if os.path.exists(file_path):
            os.remove(file_path)
    except OSError:
        pass  # Continue even if file deletion fails

    await db.delete(attachment)
    await db.commit()
