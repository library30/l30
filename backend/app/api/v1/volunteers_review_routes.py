# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Volunteer routes: application review, background checks, training."""

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import selectinload
from sqlalchemy.ext.asyncio import AsyncSession

from ...core.database import get_db
from ...models.user import User
from ...models.volunteer import (
    BackgroundCheck,
    TrainingRecord,
    VolunteerApplication,
    VolunteerApplicationStatus,
)
from ...services.volunteer_service import (
    BackgroundCheckService,
    TrainingService,
    VolunteerApplicationService,
)
from .auth import get_current_user
from .dependencies import require_staff

router = APIRouter()


# ============================================================================
# Staff-Only: Application Review
# ============================================================================


@router.get("/applications", dependencies=[Depends(require_staff)])
async def list_volunteer_applications(
    status: Optional[str] = Query(None),
    page: int = Query(1, ge=1),
    limit: int = Query(50, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
):
    """List volunteer applications for staff review."""
    query = select(VolunteerApplication).options(selectinload(VolunteerApplication.user))

    if status:
        query = query.where(VolunteerApplication.status == status)

    # Get total count
    count_query = select(func.count()).select_from(query.subquery())
    total = (await db.execute(count_query)).scalar_one()

    # Paginate
    offset = (page - 1) * limit
    query = query.order_by(VolunteerApplication.submitted_at.desc()).offset(offset).limit(limit)
    result = await db.execute(query)
    applications = result.scalars().all()

    return {
        "applications": [
            {
                "id": app.id,
                "user_id": app.user_id,
                "first_name": app.user.first_name if app.user else None,
                "last_name": app.user.last_name if app.user else None,
                "email": app.user.email if app.user else None,
                "status": app.status,
                "submitted_at": app.submitted_at,
                "preferred_roles": app.preferred_roles,
                "why_volunteer": app.why_volunteer,
                "availability_hours_per_week": app.availability_hours_per_week,
            }
            for app in applications
        ],
        "total": total,
        "page": page,
        "limit": limit,
    }


class ApplicationReviewRequest(BaseModel):
    status: str
    review_notes: Optional[str] = None
    approval_data: Optional[dict] = None


@router.post("/applications/{app_id}/review", dependencies=[Depends(require_staff)])
async def review_application(
    app_id: int,
    payload: ApplicationReviewRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Review volunteer application."""
    try:
        review_status = VolunteerApplicationStatus(payload.status)
        if review_status == VolunteerApplicationStatus.approved:
            application, volunteer = await VolunteerApplicationService.approve_and_create_profile(
                db=db, application_id=app_id, approver_id=current_user.id
            )
            return {
                "application_id": application.id,
                "volunteer_id": volunteer.id,
                "message": "Application approved and volunteer profile created",
            }
        else:
            application = await VolunteerApplicationService.review_application(
                db=db,
                application_id=app_id,
                reviewer_id=current_user.id,
                status=review_status,
                review_notes=payload.review_notes,
            )
            return {
                "application_id": application.id,
                "status": application.status,
                "message": f"Application status updated to {review_status}",
            }
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)) from e


# ============================================================================
# Background Check Endpoints
# ============================================================================


@router.post("/background-checks/{volunteer_id}", dependencies=[Depends(require_staff)])
async def initiate_background_check(
    volunteer_id: int,
    check_type: str = "criminal_record",
    provider_name: Optional[str] = None,
    db: AsyncSession = Depends(get_db),
    _guard: User = Depends(require_staff),
):
    """Initiate background check for volunteer."""
    try:
        bg_check = await BackgroundCheckService.create_background_check(
            db=db, volunteer_id=volunteer_id, check_type=check_type
        )

        if provider_name:
            bg_check = await BackgroundCheckService.mark_check_in_progress(
                db=db,
                check_id=bg_check.id,
                provider_name=provider_name,
                provider_reference_id=f"REF-{bg_check.id}",
            )

        return {
            "id": bg_check.id,
            "volunteer_id": volunteer_id,
            "status": bg_check.status,
            "message": "Background check initiated",
        }
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)) from e


@router.get("/{volunteer_id}/background-check")
async def get_background_check(
    volunteer_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Get background check status for volunteer."""
    result = await db.execute(
        select(BackgroundCheck).where(BackgroundCheck.volunteer_id == volunteer_id)
    )
    bg_check = result.scalar_one_or_none()

    if not bg_check:
        return {"message": "No background check found"}

    return {
        "id": bg_check.id,
        "status": bg_check.status,
        "completed_at": bg_check.completed_at,
        "expires_at": bg_check.expires_at,
        "result_summary": bg_check.result_summary,
        "issues_found": bg_check.issues_found,
    }


# ============================================================================
# Training Endpoints
# ============================================================================


@router.post("/{volunteer_id}/training/{training_type_id}", dependencies=[Depends(require_staff)])
async def assign_training(
    volunteer_id: int,
    training_type_id: int,
    db: AsyncSession = Depends(get_db),
    _guard: User = Depends(require_staff),
):
    """Assign training to volunteer."""
    try:
        training = await TrainingService.assign_training(
            db=db, volunteer_id=volunteer_id, training_type_id=training_type_id
        )
        return {
            "id": training.id,
            "volunteer_id": volunteer_id,
            "training_type_id": training_type_id,
            "status": training.status,
            "message": "Training assigned",
        }
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)) from e


@router.post(
    "/{volunteer_id}/training/{training_id}/complete", dependencies=[Depends(require_staff)]
)
async def mark_training_complete(
    volunteer_id: int,
    training_id: int,
    trainer_id: Optional[int] = None,
    completion_notes: Optional[str] = None,
    db: AsyncSession = Depends(get_db),
    _guard: User = Depends(require_staff),
):
    """Mark training as completed."""
    try:
        training = await TrainingService.complete_training(
            db=db, training_id=training_id, trainer_id=trainer_id, completion_notes=completion_notes
        )
        return {
            "id": training.id,
            "status": training.status,
            "completed_at": training.completed_at,
            "message": "Training marked complete",
        }
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)) from e


@router.get("/{volunteer_id}/training")
async def get_volunteer_training(
    volunteer_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Get volunteer's training records."""
    result = await db.execute(
        select(TrainingRecord).where(TrainingRecord.volunteer_id == volunteer_id)
    )
    records = result.scalars().all()

    return [
        {
            "id": record.id,
            "training_type_id": record.training_type_id,
            "status": record.status,
            "completed_at": record.completed_at,
            "expires_at": record.expires_at,
        }
        for record in records
    ]
