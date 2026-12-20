# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Home delivery routes: patron self-service delivery management and feedback."""

from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload, selectinload

from ...core.database import get_db
from ...models.home_delivery import (
    Delivery,
    DeliveryFeedback,
    DeliveryRoute,
    DeliveryStatus,
    DeliveryVolunteer,
    HomeDeliveryEnrollment,
)
from ...models.user import User
from ...schemas.home_delivery import (
    DeliveryFeedbackCreate,
    DeliveryFeedbackFollowUp,
    DeliveryFeedbackResponse,
    DeliveryResponse,
)
from ...services.home_delivery_service import (
    HomeDeliveryFeedbackService,
)
from .dependencies import require_authenticated, require_staff
from .home_delivery_deliveries_helpers import _build_delivery_response

router = APIRouter()


# ============================================================================
# Patron Self-Service Delivery Management
# ============================================================================


@router.post("/deliveries/my/{delivery_id}/reschedule", response_model=DeliveryResponse)
async def reschedule_my_delivery(
    delivery_id: int,
    new_date: date = Query(..., description="New delivery date"),
    reason: Optional[str] = Query(None, max_length=500, description="Reason for rescheduling"),
    current_user: User = Depends(require_authenticated),
    db: AsyncSession = Depends(get_db),
):
    """Request to reschedule a delivery (patron-facing)."""
    # Get patron's enrollment
    enrollment_result = await db.execute(
        select(HomeDeliveryEnrollment).where(HomeDeliveryEnrollment.patron_id == current_user.id)
    )
    enrollment = enrollment_result.scalar_one_or_none()

    if not enrollment:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No enrollment found")

    # Get delivery
    result = await db.execute(
        select(Delivery).where(Delivery.id == delivery_id, Delivery.enrollment_id == enrollment.id)
    )
    delivery = result.scalar_one_or_none()

    if not delivery:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Delivery not found")

    # Only allow rescheduling deliveries that haven't been packed yet
    if delivery.status not in [DeliveryStatus.scheduled, DeliveryStatus.items_selected]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cannot reschedule delivery in {delivery.status} status",
        )

    # Validate new date is in the future
    from datetime import date as date_type

    if new_date <= date_type.today():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="New date must be in the future"
        )

    # Update delivery
    delivery.scheduled_date = new_date
    if reason:
        delivery.patron_notes = f"Rescheduled by patron: {reason}"

    await db.commit()

    # Reload with relationships
    result = await db.execute(
        select(Delivery)
        .options(
            joinedload(Delivery.enrollment).joinedload(HomeDeliveryEnrollment.patron),
            joinedload(Delivery.route),
        )
        .where(Delivery.id == delivery.id)
    )
    delivery = result.scalar_one()

    return _build_delivery_response(delivery)


@router.get("/deliveries/my/tracking/{delivery_id}")
async def track_my_delivery(
    delivery_id: int,
    current_user: User = Depends(require_authenticated),
    db: AsyncSession = Depends(get_db),
):
    """Get mobile-friendly tracking info for a delivery."""
    # Get patron's enrollment
    enrollment_result = await db.execute(
        select(HomeDeliveryEnrollment).where(HomeDeliveryEnrollment.patron_id == current_user.id)
    )
    enrollment = enrollment_result.scalar_one_or_none()

    if not enrollment:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No enrollment found")

    # Get delivery with route and volunteer info
    result = await db.execute(
        select(Delivery)
        .options(
            joinedload(Delivery.route)
            .joinedload(DeliveryRoute.volunteer)
            .joinedload(DeliveryVolunteer.user),
            selectinload(Delivery.items),
        )
        .where(Delivery.id == delivery_id, Delivery.enrollment_id == enrollment.id)
    )
    delivery = result.unique().scalar_one_or_none()

    if not delivery:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Delivery not found")

    # Build timeline
    timeline = _build_delivery_timeline(delivery)

    # Format time window
    time_window = None
    if delivery.scheduled_time_start and delivery.scheduled_time_end:
        time_window = f"{delivery.scheduled_time_start} - {delivery.scheduled_time_end}"
    elif delivery.scheduled_time_start:
        time_window = f"after {delivery.scheduled_time_start}"
    elif delivery.scheduled_time_end:
        time_window = f"before {delivery.scheduled_time_end}"

    # Get volunteer name if route is assigned
    volunteer_name = None
    if delivery.route and delivery.route.volunteer and delivery.route.volunteer.user:
        volunteer_name = delivery.route.volunteer.user.first_name

    # Status display mapping
    status_display_map = {
        DeliveryStatus.scheduled: "Scheduled",
        DeliveryStatus.items_selected: "Items Being Selected",
        DeliveryStatus.packed: "Ready for Delivery",
        DeliveryStatus.out_for_delivery: "Out for Delivery",
        DeliveryStatus.delivered: "Delivered",
        DeliveryStatus.delivery_failed: "Delivery Unsuccessful",
        DeliveryStatus.picked_up: "Items Picked Up",
        DeliveryStatus.cancelled: "Cancelled",
    }

    return {
        "delivery_id": delivery.id,
        "status": delivery.status,
        "status_display": status_display_map.get(delivery.status, str(delivery.status)),
        "scheduled_date": delivery.scheduled_date,
        "time_window": time_window,
        "delivery_address": delivery.delivery_address,
        "items_count": delivery.items_count or 0,
        "estimated_arrival": time_window,  # Could be enhanced with real-time tracking
        "volunteer_name": volunteer_name,
        "is_out_for_delivery": delivery.status == DeliveryStatus.out_for_delivery,
        "can_reschedule": delivery.status
        in [DeliveryStatus.scheduled, DeliveryStatus.items_selected],
        "timeline": timeline,
    }


def _build_delivery_timeline(delivery: Delivery) -> list[dict]:
    timeline = []

    # Scheduled
    timeline.append(
        {
            "event": "scheduled",
            "timestamp": delivery.created_at,
            "description": f"Delivery scheduled for {delivery.scheduled_date}",
            "completed": True,
        }
    )

    # Items selected
    if delivery.status != DeliveryStatus.scheduled:
        timeline.append(
            {
                "event": "items_selected",
                "timestamp": None,
                "description": f"{delivery.items_count or 0} items selected",
                "completed": delivery.status not in [DeliveryStatus.scheduled],
            }
        )

    # Packed
    timeline.append(
        {
            "event": "packed",
            "timestamp": delivery.packed_at,
            "description": "Items packed and ready",
            "completed": delivery.packed_at is not None,
        }
    )

    # Out for delivery
    timeline.append(
        {
            "event": "out_for_delivery",
            "timestamp": delivery.out_for_delivery_at,
            "description": "Out for delivery",
            "completed": delivery.out_for_delivery_at is not None,
        }
    )

    # Delivered or failed
    if delivery.status == DeliveryStatus.delivered:
        timeline.append(
            {
                "event": "delivered",
                "timestamp": delivery.delivered_at,
                "description": "Delivered successfully",
                "completed": True,
            }
        )
    elif delivery.status == DeliveryStatus.delivery_failed:
        timeline.append(
            {
                "event": "delivery_failed",
                "timestamp": delivery.delivery_failed_at,
                "description": f"Delivery unsuccessful: {delivery.failure_reason or 'Unknown reason'}",
                "completed": True,
            }
        )
    else:
        timeline.append(
            {
                "event": "delivered",
                "timestamp": None,
                "description": "Awaiting delivery",
                "completed": False,
            }
        )

    return timeline


# ============================================================================
# Patron Feedback
# ============================================================================


@router.post(
    "/deliveries/{delivery_id}/feedback",
    response_model=DeliveryFeedbackResponse,
    status_code=status.HTTP_201_CREATED,
)
async def submit_feedback(
    delivery_id: int,
    data: DeliveryFeedbackCreate,
    current_user: User = Depends(require_authenticated),
    db: AsyncSession = Depends(get_db),
):
    """Submit feedback for a delivery (patron-facing)."""
    # Verify patron owns this delivery
    enrollment_result = await db.execute(
        select(HomeDeliveryEnrollment).where(HomeDeliveryEnrollment.patron_id == current_user.id)
    )
    enrollment = enrollment_result.scalar_one_or_none()

    if not enrollment:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Delivery not found")

    delivery_result = await db.execute(
        select(Delivery).where(Delivery.id == delivery_id, Delivery.enrollment_id == enrollment.id)
    )
    if not delivery_result.scalar_one_or_none():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Delivery not found")

    try:
        feedback = await HomeDeliveryFeedbackService.submit_feedback(
            db=db, delivery_id=delivery_id, data=data.model_dump()
        )

        return DeliveryFeedbackResponse.model_validate(feedback)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)) from e


@router.get("/staff/feedback/requiring-followup", response_model=list[DeliveryFeedbackResponse])
async def get_feedback_requiring_followup(
    staff_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """Get all feedback requiring follow-up."""
    result = await db.execute(
        select(DeliveryFeedback)
        .options(joinedload(DeliveryFeedback.follow_up_by))
        .where(
            DeliveryFeedback.requires_follow_up == True,
            DeliveryFeedback.follow_up_completed == False,
        )
        .order_by(DeliveryFeedback.submitted_at.asc())
    )
    feedbacks = result.unique().scalars().all()

    return [
        DeliveryFeedbackResponse(
            **{k: v for k, v in f.__dict__.items() if not k.startswith("_")},
            follow_up_by_name=f.follow_up_by.full_name if f.follow_up_by else None,
        )
        for f in feedbacks
    ]


@router.post("/staff/feedback/{feedback_id}/follow-up", response_model=DeliveryFeedbackResponse)
async def complete_feedback_followup(
    feedback_id: int,
    data: DeliveryFeedbackFollowUp,
    staff_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """Complete follow-up for feedback."""
    try:
        feedback = await HomeDeliveryFeedbackService.complete_follow_up(
            db=db, feedback_id=feedback_id, staff_id=staff_user.id, notes=data.follow_up_notes
        )

        return DeliveryFeedbackResponse(
            **{k: v for k, v in feedback.__dict__.items() if not k.startswith("_")},
            follow_up_by_name=staff_user.full_name,
        )
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)) from e
