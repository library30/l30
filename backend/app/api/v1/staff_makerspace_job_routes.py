# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Staff makerspace job queue routes."""

from app.core.logging import get_logger

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from ...core.database import get_db
from ...core.pagination_config import PaginationDefaults
from ...core.rate_limit import limiter
from ...models.makerspace import (
    JobStatus,
    JobPriority,
)
from ...models.user import User
from ...schemas.makerspace import (
    JobResponse,
    JobWithDetails,
    JobReview,
    JobComplete,
    JobPickup,
    StaffJobListResponse,
)
from ...services.makerspace_service import (
    JobQueueService,
)
from .dependencies import require_staff

logger = get_logger(__name__)

router = APIRouter()


# =============================================================================
# Job Queue Management
# =============================================================================


@router.get("/jobs", response_model=StaffJobListResponse)
@limiter.limit("60/minute")
async def list_jobs(
    request: Request,
    user_id: int | None = Query(None),
    resource_id: int | None = Query(None),
    status: JobStatus | None = Query(None),
    priority: JobPriority | None = Query(None),
    page: int = Query(1, ge=1),
    per_page: int = Query(
        PaginationDefaults.DEFAULT_PAGE_SIZE, ge=1, le=PaginationDefaults.MAX_PAGE_SIZE
    ),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
) -> StaffJobListResponse:
    """List all jobs with filtering."""
    jobs, total = await JobQueueService.get_jobs(
        db,
        user_id=user_id,
        resource_id=resource_id,
        status=status,
        priority=priority,
        page=page,
        per_page=per_page,
    )

    items = []
    for job in jobs:
        j_data = JobResponse.model_validate(job).model_dump()
        j_data["user_name"] = job.user.full_name if job.user else None
        j_data["user_email"] = job.user.email if job.user else None
        j_data["resource_name"] = job.resource.name if job.resource else None
        items.append(JobWithDetails(**j_data))

    return StaffJobListResponse(items=items, total=total, page=page, per_page=per_page)


@router.get("/jobs/queue", response_model=list[JobWithDetails])
@limiter.limit("60/minute")
async def get_job_queue(
    request: Request,
    resource_id: int | None = Query(None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Get the current job queue."""
    jobs = await JobQueueService.get_queue(db, resource_id)

    results = []
    for job in jobs:
        j_dict = JobResponse.model_validate(job).model_dump()
        j_dict["user_name"] = job.user.full_name if job.user else None
        j_dict["user_email"] = job.user.email if job.user else None
        j_dict["resource_name"] = job.resource.name if job.resource else None
        results.append(JobWithDetails(**j_dict))

    return results


@router.post("/jobs/{job_id}/review", response_model=JobResponse)
@limiter.limit("30/minute")
async def review_job(
    request: Request,
    job_id: int,
    review: JobReview,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Review a submitted job."""
    job = await JobQueueService.get_by_id(db, job_id)
    if not job:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")

    estimates = None
    if review.approved:
        estimates = {
            "print_time_minutes": review.estimated_print_time_minutes,
            "material_grams": review.estimated_material_grams,
            "cost": review.estimated_cost,
        }

    try:
        job = await JobQueueService.review(
            db,
            job,
            reviewed_by_id=current_user.id,
            approved=review.approved,
            notes=review.notes,
            rejection_reason=review.rejection_reason,
            estimates=estimates,
        )
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)) from e

    logger.info(
        f"Job {job.job_number} {'approved' if review.approved else 'rejected'} "
        f"by user {current_user.id}"
    )

    # Serialize before notifying: the notification commits, which expires `job`, and
    # serializing an expired instance lazy-loads outside the greenlet context.
    response = JobResponse.model_validate(job)

    # Send approval/rejection notification
    try:
        from ...services.makerspace_notification_service import MakerspaceNotificationService

        if review.approved:
            await MakerspaceNotificationService.notify_job_approved(db, job)
        else:
            await MakerspaceNotificationService.notify_job_rejected(db, job)
    except Exception as e:  # noqa: BLE001  # best-effort job review notification
        logger.warning(f"Failed to send job review notification: {e}")

    return response


@router.post("/jobs/{job_id}/start", response_model=JobResponse)
@limiter.limit("30/minute")
async def start_job(
    request: Request,
    job_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Start processing a job."""
    job = await JobQueueService.get_by_id(db, job_id)
    if not job:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")

    try:
        job = await JobQueueService.start_job(db, job)
        logger.info(f"Job {job.job_number} started by user {current_user.id}")
        return JobResponse.model_validate(job)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)) from e


@router.post("/jobs/{job_id}/complete", response_model=JobResponse)
@limiter.limit("30/minute")
async def complete_job(
    request: Request,
    job_id: int,
    completion: JobComplete,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Mark a job as completed."""
    job = await JobQueueService.get_by_id(db, job_id)
    if not job:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")

    consumables = None
    if completion.consumable_usage:
        consumables = [c.model_dump() for c in completion.consumable_usage]

    try:
        job = await JobQueueService.complete_job(
            db,
            job,
            actual_time_minutes=completion.actual_print_time_minutes,
            actual_material_grams=completion.actual_material_grams,
            consumables_used=consumables,
            notes=completion.notes,
        )
        logger.info(f"Job {job.job_number} completed by user {current_user.id}")
        return JobResponse.model_validate(job)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)) from e


@router.post("/jobs/{job_id}/ready-pickup", response_model=JobResponse)
@limiter.limit("30/minute")
async def mark_ready_pickup(
    request: Request,
    job_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Mark a job as ready for pickup."""
    job = await JobQueueService.get_by_id(db, job_id)
    if not job:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")

    try:
        job = await JobQueueService.mark_ready_for_pickup(db, job)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)) from e

    logger.info(f"Job {job.job_number} marked ready for pickup by user {current_user.id}")

    # Serialize before notifying: the notification commits, which expires `job`, and
    # serializing an expired instance lazy-loads outside the greenlet context.
    response = JobResponse.model_validate(job)

    # Send ready-for-pickup notification
    try:
        from ...services.makerspace_notification_service import MakerspaceNotificationService

        await MakerspaceNotificationService.notify_job_ready_pickup(db, job)
    except Exception as e:  # noqa: BLE001  # best-effort pickup notification
        logger.warning(f"Failed to send ready-for-pickup notification: {e}")

    return response


@router.post("/jobs/{job_id}/pickup", response_model=JobResponse)
@limiter.limit("30/minute")
async def mark_picked_up(
    request: Request,
    job_id: int,
    pickup: JobPickup,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Mark a job as picked up."""
    job = await JobQueueService.get_by_id(db, job_id)
    if not job:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")

    try:
        job = await JobQueueService.mark_picked_up(db, job, job.user_id)
        logger.info(f"Job {job.job_number} marked as picked up by user {current_user.id}")
        return JobResponse.model_validate(job)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)) from e


@router.post("/jobs/{job_id}/fail")
@limiter.limit("30/minute")
async def fail_job(
    request: Request,
    job_id: int,
    reason: str = Query(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Mark a job as failed."""
    job = await JobQueueService.get_by_id(db, job_id)
    if not job:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")

    try:
        await JobQueueService.fail_job(db, job, reason)
        logger.info(f"Job {job.job_number} marked as failed by user {current_user.id}")
        return {"message": "Job marked as failed"}
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)) from e


@router.post("/jobs/reorder", response_model=list[JobResponse])
@limiter.limit("10/minute")
async def reorder_queue(
    request: Request,
    job_ids: list[int],
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Reorder the job queue."""
    jobs = await JobQueueService.reorder_queue(db, job_ids)
    logger.info(f"Queue reordered by user {current_user.id}")
    return [JobResponse.model_validate(job) for job in jobs]
