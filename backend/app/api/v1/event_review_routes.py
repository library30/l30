# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Event review and review-moderation routes."""

from app.core.logging import get_logger
from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from ...core.database import get_db
from ...core.pagination import PaginationParams, calculate_total_pages
from ...core.shortcuts import get_or_404
from ...core.rate_limit import limiter
from ...models.event import Event
from ...models.event_registration import EventRegistration, EventRegistrationStatus
from ...models.event_review import EventReview, ReviewModerationStatus
from ...models.user import User
from ...schemas.common import PaginatedResponse, PaginationInfo
from ...schemas.event_review import (
    EventReviewCreate,
    EventReviewResponse,
    EventReviewSummary,
    EventReviewDetailResponse,
    ReviewModerationAction,
    ReviewModerationQueue,
    EventReviewEditRequest,
)
from .auth import get_current_user
from .dependencies import require_staff
from .event_helpers import normalize_email

logger = get_logger(__name__)

router = APIRouter()


# ============================================================================
# Event Review Moderation Endpoints
# ============================================================================


@router.get("/moderation/queue", response_model=PaginatedResponse[ReviewModerationQueue])
async def get_moderation_queue(
    pagination: PaginationParams = Depends(),
    status_filter: str = Query(
        "PENDING", description="Filter by status: PENDING, APPROVED, REJECTED"
    ),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """
    Get moderation queue for staff to review pending reviews.
    Requires staff or admin role.
    """
    # Build base count query
    count_query = select(func.count(EventReview.id)).join(Event, EventReview.event_id == Event.id)

    # Build base data query
    query = select(EventReview, Event.title).join(Event, EventReview.event_id == Event.id)

    # Filter by status
    if status_filter.upper() in ["PENDING", "APPROVED", "REJECTED"]:
        _status = status_filter.lower()
        query = query.where(EventReview.moderation_status == _status)
        count_query = count_query.where(EventReview.moderation_status == _status)

    # Count
    total_result = await db.execute(count_query)
    total = total_result.scalar() or 0

    # Order by created_at descending (newest first)
    query = (
        query.order_by(EventReview.created_at.desc())
        .offset(pagination.offset)
        .limit(pagination.limit)
    )

    result = await db.execute(query)
    rows = result.all()

    # Convert rows to ReviewModerationQueue responses
    items = []
    for review, event_title in rows:
        items.append(
            ReviewModerationQueue(
                id=review.id,
                event_id=review.event_id,
                event_title=event_title,
                patron_email=review.patron_email,
                rating=review.rating,
                comment=review.comment,
                created_at=review.created_at,
                moderation_status=review.moderation_status,
            )
        )

    total_pages = calculate_total_pages(total, pagination.page_size)
    return PaginatedResponse(
        data=items,
        pagination=PaginationInfo(
            page=pagination.page,
            per_page=pagination.page_size,
            total=total,
            total_pages=total_pages,
            has_next=pagination.page < total_pages,
            has_previous=pagination.page > 1,
        ),
    )


@router.post("/reviews/{review_id}/moderate", response_model=EventReviewDetailResponse)
async def moderate_review(
    review_id: int,
    action: ReviewModerationAction,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """
    Perform moderation action on a review (approve/reject/remove).
    Requires staff or admin role.

    Actions:
    - approve: Approve the review for display
    - reject: Reject the review (don't display, but keep record)
    - remove: Remove inappropriate content (set is_removed flag)
    """
    # Get the review
    review = await get_or_404(db, EventReview, review_id, "Review not found")

    now = datetime.now(timezone.utc)
    action_lower = action.action.lower()

    if action_lower == "approve":
        review.moderation_status = ReviewModerationStatus.APPROVED.value
        review.moderated_by = current_user.email
        review.moderated_at = now
        review.moderation_reason = action.reason
        logger.info(f"Review {review_id} approved by user_id={current_user.id}")

    elif action_lower == "reject":
        review.moderation_status = ReviewModerationStatus.REJECTED.value
        review.moderated_by = current_user.email
        review.moderated_at = now
        review.moderation_reason = action.reason
        logger.info(f"Review {review_id} rejected by user_id={current_user.id}: {action.reason}")

    elif action_lower == "remove":
        review.is_removed = 1
        review.removed_by = current_user.email
        review.removed_at = now
        review.removal_reason = action.reason
        logger.warning(f"Review {review_id} removed by user_id={current_user.id}: {action.reason}")

    else:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid action. Must be 'approve', 'reject', or 'remove'",
        )

    await db.commit()
    await db.refresh(review)

    return EventReviewDetailResponse.model_validate(review)


@router.patch("/reviews/{review_id}/hide", response_model=EventReviewDetailResponse)
async def hide_review(
    review_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """
    Hide a review from public display by flipping moderation_status to REJECTED.
    Staff-only escape hatch for the trust-by-default review flow.
    """
    review = await get_or_404(db, EventReview, review_id, "Review not found")

    review.moderation_status = ReviewModerationStatus.REJECTED.value
    review.moderated_by = current_user.email
    review.moderated_at = datetime.now(timezone.utc)
    review.moderation_reason = "Hidden by staff"

    await db.commit()
    await db.refresh(review)

    logger.info(f"Review {review_id} hidden by user_id={current_user.id}")

    return EventReviewDetailResponse.model_validate(review)


@router.patch("/reviews/{review_id}/edit", response_model=EventReviewDetailResponse)
async def edit_review_by_staff(
    review_id: int,
    edit: EventReviewEditRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """
    Edit a review comment as part of moderation workflow.
    This action approves the review after edits unless removed separately.
    """
    review = await get_or_404(db, EventReview, review_id, "Review not found")

    now = datetime.now(timezone.utc)

    review.comment = edit.comment
    review.moderation_status = ReviewModerationStatus.APPROVED.value
    review.moderated_by = current_user.email
    review.moderated_at = now
    if edit.reason:
        review.moderation_reason = f"Edited by staff: {edit.reason}"
    else:
        review.moderation_reason = "Edited by staff"

    review.is_removed = 0
    review.removal_reason = None
    review.removed_by = None
    review.removed_at = None

    await db.commit()
    await db.refresh(review)

    logger.info(f"Review {review_id} edited by user_id={current_user.id}")

    return EventReviewDetailResponse.model_validate(review)


@router.delete("/reviews/{review_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_review_by_staff(
    review_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """
    Permanently delete a review. Requires staff or admin role.
    Use moderate endpoint with 'remove' action to flag as removed instead.
    """
    # Get the review
    review = await get_or_404(db, EventReview, review_id, "Review not found")

    await db.delete(review)
    await db.commit()

    logger.warning(f"Review {review_id} permanently deleted by user_id={current_user.id}")

    return {"message": "Review deleted successfully"}


@router.get("/reviews/stats", response_model=dict)
async def get_moderation_stats(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """
    Get moderation statistics for staff dashboard.
    Requires staff or admin role.
    """
    # Count reviews by status
    stats_result = await db.execute(
        select(EventReview.moderation_status, func.count(EventReview.id)).group_by(
            EventReview.moderation_status
        )
    )
    stats = {}
    for mod_status, count in stats_result.all():
        stats[mod_status] = count

    # Count removed reviews
    removed_result = await db.execute(
        select(func.count(EventReview.id)).where(EventReview.is_removed == 1)
    )
    removed_count = removed_result.scalar() or 0

    return {
        "by_status": stats,
        "removed_count": removed_count,
        "total": sum(stats.values()),
        "pending": stats.get("PENDING", 0),
        "approved": stats.get("APPROVED", 0),
        "rejected": stats.get("REJECTED", 0),
    }


# ============================================================================
# Event Review Endpoints
# ============================================================================


@router.post(
    "/{event_id}/reviews", response_model=EventReviewResponse, status_code=status.HTTP_201_CREATED
)
@limiter.limit("10/minute")
async def submit_event_review(
    request: Request,
    event_id: int,
    review: EventReviewCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Submit a review for a past event.
    Only allows reviews from people who registered (confirmed) for the event.

    Reviews are automatically analyzed for:
    - Spam/advertising
    - Hate speech
    - Excessive caps/punctuation
    - Suspicious patterns
    - Off-topic content
    - Duplicates

    Flagged reviews (score > 70) are queued for staff review.
    """
    # Check event exists
    event = await get_or_404(db, Event, event_id, "Event not found")

    # Check event has ended
    now = datetime.now(timezone.utc)
    if event.start_time > now:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot review an event that hasn't happened yet",
        )

    # Normalize email
    normalized_email = normalize_email(review.patron_email)

    # Check user attended the event (had a confirmed registration)
    reg_result = await db.execute(
        select(EventRegistration)
        .where(EventRegistration.event_id == event_id)
        .where(func.lower(EventRegistration.patron_email) == normalized_email)
        .where(EventRegistration.status == EventRegistrationStatus.CONFIRMED.value)
    )
    registration = reg_result.scalar_one_or_none()
    if not registration:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You must have attended this event to leave a review",
        )

    # Check for existing review
    existing_review = await db.execute(
        select(EventReview)
        .where(EventReview.event_id == event_id)
        .where(func.lower(EventReview.patron_email) == normalized_email)
    )
    if existing_review.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="You have already reviewed this event"
        )

    # Create review (auto-approved; staff can hide via PATCH /events/reviews/{id}/hide)
    new_review = EventReview(
        event_id=event_id,
        patron_email=normalized_email,
        rating=review.rating,
        comment=review.comment,
        moderation_status=ReviewModerationStatus.APPROVED.value,
    )
    db.add(new_review)
    await db.commit()
    await db.refresh(new_review)

    # Run content flagging analysis if comment exists
    if review.comment:
        try:
            from ...services.content_flagging_service import ContentFlaggingService

            analysis_result = await ContentFlaggingService.analyze_review(
                db=db,
                text=review.comment,
                user_email=normalized_email,
                review_id=new_review.id,
                review_type="event_review",
            )

            # Save flags to database
            if analysis_result.should_flag:
                await ContentFlaggingService.save_flags(
                    db=db,
                    review_id=new_review.id,
                    review_type="event_review",
                    analysis_result=analysis_result,
                )

                logger.info(
                    f"Event review flagged for moderation: event={event_id}, "
                    f"score={analysis_result.overall_score}, review_id={new_review.id}"
                )
        except Exception as e:  # noqa: BLE001  # best-effort moderation — must not fail review submission
            # Log error but don't fail the review submission
            logger.error(f"Error running content flagging for review {new_review.id}: {e}")

    logger.info(f"Event review submitted: event={event_id}, rating={review.rating}")

    return new_review


@router.get("/{event_id}/reviews", response_model=PaginatedResponse[EventReviewResponse])
@limiter.limit("60/minute")
async def get_event_reviews(
    request: Request,
    event_id: int,
    pagination: PaginationParams = Depends(),
    db: AsyncSession = Depends(get_db),
):
    """Get all approved reviews for an event. Only shows approved reviews to patrons."""
    # Check event exists
    await get_or_404(db, Event, event_id, "Event not found")

    # Base filters for approved, non-removed reviews
    base_filters = [
        EventReview.event_id == event_id,
        EventReview.moderation_status == ReviewModerationStatus.APPROVED.value,
        EventReview.is_removed == 0,
    ]

    # Count query
    count_result = await db.execute(select(func.count(EventReview.id)).where(*base_filters))
    total = count_result.scalar() or 0

    # Data query
    reviews_result = await db.execute(
        select(EventReview)
        .where(*base_filters)
        .order_by(EventReview.created_at.desc())
        .offset(pagination.offset)
        .limit(pagination.limit)
    )
    reviews = reviews_result.scalars().all()

    total_pages = calculate_total_pages(total, pagination.page_size)
    # Redact patron_email from public review responses (PII protection)
    redacted_reviews = []
    for r in reviews:
        review_data = EventReviewResponse.model_validate(r)
        review_data.patron_email = None
        redacted_reviews.append(review_data)
    return PaginatedResponse(
        data=redacted_reviews,
        pagination=PaginationInfo(
            page=pagination.page,
            per_page=pagination.page_size,
            total=total,
            total_pages=total_pages,
            has_next=pagination.page < total_pages,
            has_previous=pagination.page > 1,
        ),
    )


@router.get("/{event_id}/reviews/summary", response_model=EventReviewSummary)
@limiter.limit("60/minute")
async def get_event_review_summary(
    request: Request,
    event_id: int,
    db: AsyncSession = Depends(get_db),
):
    """Get review summary (average rating, distribution) for an event. Only counts approved reviews."""
    # Check event exists
    await get_or_404(db, Event, event_id, "Event not found")

    # Get average rating and total count (only approved, non-removed reviews)
    stats_result = await db.execute(
        select(func.avg(EventReview.rating), func.count(EventReview.id))
        .where(EventReview.event_id == event_id)
        .where(EventReview.moderation_status == ReviewModerationStatus.APPROVED.value)
        .where(EventReview.is_removed == 0)
    )
    stats_row = stats_result.one()
    average_rating = round(float(stats_row[0]), 1) if stats_row[0] else None
    total_reviews = stats_row[1] or 0

    # Get rating distribution (only approved, non-removed reviews)
    distribution_result = await db.execute(
        select(EventReview.rating, func.count(EventReview.id))
        .where(EventReview.event_id == event_id)
        .where(EventReview.moderation_status == ReviewModerationStatus.APPROVED.value)
        .where(EventReview.is_removed == 0)
        .group_by(EventReview.rating)
    )
    rating_distribution = {i: 0 for i in range(1, 6)}
    for row in distribution_result.all():
        rating_distribution[row[0]] = row[1]

    return EventReviewSummary(
        event_id=event_id,
        average_rating=average_rating,
        total_reviews=total_reviews,
        rating_distribution=rating_distribution,
    )
