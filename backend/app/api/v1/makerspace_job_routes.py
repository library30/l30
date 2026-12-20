# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Makerspace job queue routes: jobs, cost calculation, public queue status."""

from app.core.logging import get_logger
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession

from ...core.database import get_db
from ...core.pagination_config import PaginationDefaults
from ...core.rate_limit import limiter
from ...models.makerspace import (
    JobStatus,
)
from ...models.user import User
from ...schemas.common import PaginationInfo
from ...schemas.makerspace import (
    JobCreate,
    JobResponse,
    JobWithDetails,
    CostEstimate,
    CostCalculationRequest,
    PaginatedJobWithDetailsResponse,
    QueueJobItem,
    QueueStatusResponse,
)
from ...services.makerspace_service import (
    MakerspaceResourceService,
    CertificationService,
    JobQueueService,
    MakerspacePaymentService,
)
from .auth import get_current_user
from .dependencies import is_staff_or_admin

logger = get_logger(__name__)

router = APIRouter()


# =============================================================================
# Job Queue Endpoints
# =============================================================================


@router.get("/my/jobs", response_model=PaginatedJobWithDetailsResponse)
@limiter.limit("60/minute")
async def get_my_jobs(
    request: Request,
    status: JobStatus | None = Query(None),
    page: int = Query(1, ge=1),
    per_page: int = Query(
        PaginationDefaults.DEFAULT_PAGE_SIZE, ge=1, le=PaginationDefaults.MAX_PAGE_SIZE
    ),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get current user's jobs."""
    jobs, total = await JobQueueService.get_jobs(
        db, user_id=current_user.id, status=status, page=page, per_page=per_page
    )

    items = []
    for job in jobs:
        j_dict = JobResponse.model_validate(job).model_dump()
        j_dict["user_name"] = current_user.full_name
        j_dict["user_email"] = current_user.email
        j_dict["resource_name"] = job.resource.name if job.resource else None
        items.append(JobWithDetails(**j_dict))

    total_pages = (total + per_page - 1) // per_page if per_page > 0 else 0
    return PaginatedJobWithDetailsResponse(
        data=items,
        pagination=PaginationInfo(
            page=page,
            per_page=per_page,
            total=total,
            total_pages=total_pages,
            has_next=page < total_pages,
            has_previous=page > 1,
        ),
    )


@router.post("/jobs", response_model=JobResponse, status_code=status.HTTP_201_CREATED)
@limiter.limit("10/minute")
async def submit_job(
    request: Request,
    job_data: JobCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Submit a new job to the queue."""
    # Check certification if resource requires it
    if job_data.resource_id:
        resource = await MakerspaceResourceService.get_by_id(db, job_data.resource_id)
        if resource and resource.requires_certification and resource.certification_type_id:
            is_certified = await CertificationService.check_user_certified(
                db, current_user.id, resource.certification_type_id
            )
            if not is_certified:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Certification required to use this equipment",
                )

    job = await JobQueueService.submit(
        db, user_id=current_user.id, data=job_data.model_dump(exclude_unset=True)
    )

    logger.info(f"Job {job.job_number} submitted by user {current_user.id}")

    # Send job submission notification
    try:
        from ...services.makerspace_notification_service import MakerspaceNotificationService

        job.user = current_user
        await MakerspaceNotificationService.notify_job_submitted(db, job)
    except Exception as e:  # noqa: BLE001  # best-effort notification — job already submitted
        logger.warning(f"Failed to send job submission notification: {e}")

    return JobResponse.model_validate(job)


@router.post("/jobs/upload")
@limiter.limit("5/minute")
async def upload_job_file(
    request: Request,
    job_id: int = Query(...),
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Upload a file for a job."""
    job = await JobQueueService.get_by_id(db, job_id)
    if not job:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")

    if job.user_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not authorized")

    if job.status != JobStatus.submitted:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Cannot upload file for this job"
        )

    # Validate file type
    allowed_extensions = [".stl", ".obj", ".gcode", ".3mf", ".svg", ".dxf"]
    file_ext = "." + file.filename.rsplit(".", 1)[-1].lower() if "." in file.filename else ""

    if file_ext not in allowed_extensions:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"File type not allowed. Allowed types: {', '.join(allowed_extensions)}",
        )

    # Read and validate file size
    MAX_MAKERSPACE_UPLOAD_SIZE = 100 * 1024 * 1024  # 100 MB
    content = await file.read()
    if len(content) > MAX_MAKERSPACE_UPLOAD_SIZE:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"File too large. Maximum size is {MAX_MAKERSPACE_UPLOAD_SIZE // (1024 * 1024)} MB",
        )
    if len(content) == 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file is empty",
        )

    # SECURITY: Sanitize filename to prevent path traversal attacks.
    # file.filename is user-controlled and could contain ../../ sequences.
    from pathlib import Path as FilePath
    import os

    safe_filename = FilePath(file.filename).name  # strips directory components
    if not safe_filename or safe_filename.startswith("."):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid filename",
        )

    upload_dir = f"/tmp/makerspace_uploads/{job.job_number}"
    os.makedirs(upload_dir, exist_ok=True)
    file_path = os.path.join(upload_dir, safe_filename)

    # Verify resolved path stays within upload directory
    resolved = os.path.realpath(file_path)
    if not resolved.startswith(os.path.realpath(upload_dir) + os.sep):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid filename",
        )

    import aiofiles

    async with aiofiles.open(file_path, "wb") as f:
        await f.write(content)

    # Update job with file info
    job.file_name = safe_filename
    job.file_path = file_path
    job.file_size_bytes = len(content)
    job.file_format = file_ext
    job.status = JobStatus.pending_review

    await db.commit()

    logger.info(
        "Upload audit: user_id=%s filename=%s size=%s format=%s job_id=%s timestamp=%s",
        current_user.id,
        safe_filename,
        len(content),
        file_ext,
        job.id,
        datetime.now(timezone.utc).isoformat(),
    )
    return {
        "message": "File uploaded successfully",
        "file_name": safe_filename,
        "file_size": len(content),
    }


@router.get("/jobs/{job_id}", response_model=JobWithDetails)
@limiter.limit("120/minute")
async def get_job(
    request: Request,
    job_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get a specific job."""
    job = await JobQueueService.get_by_id(db, job_id)
    if not job:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")

    if job.user_id != current_user.id and not is_staff_or_admin(current_user):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not authorized")

    j_dict = JobResponse.model_validate(job).model_dump()
    j_dict["user_name"] = job.user.full_name if job.user else None
    j_dict["user_email"] = job.user.email if job.user else None
    j_dict["resource_name"] = job.resource.name if job.resource else None

    return JobWithDetails(**j_dict)


@router.get("/jobs/number/{job_number}", response_model=JobWithDetails)
@limiter.limit("120/minute")
async def get_job_by_number(
    request: Request,
    job_number: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get a job by job number."""
    job = await JobQueueService.get_by_job_number(db, job_number)
    if not job:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")

    if job.user_id != current_user.id and not is_staff_or_admin(current_user):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not authorized")

    j_dict = JobResponse.model_validate(job).model_dump()
    j_dict["user_name"] = job.user.full_name if job.user else None
    j_dict["user_email"] = job.user.email if job.user else None
    j_dict["resource_name"] = job.resource.name if job.resource else None

    return JobWithDetails(**j_dict)


@router.delete("/jobs/{job_id}", status_code=status.HTTP_204_NO_CONTENT)
@limiter.limit("10/minute")
async def cancel_job(
    request: Request,
    job_id: int,
    reason: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Cancel a job."""
    job = await JobQueueService.get_by_id(db, job_id)
    if not job:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")

    if job.user_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not authorized")

    try:
        await JobQueueService.cancel_job(db, job, reason)
        logger.info(f"Job {job.job_number} cancelled by user {current_user.id}")
        return None
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)) from e


# =============================================================================
# Cost Calculation Endpoints
# =============================================================================


@router.post("/calculate-cost", response_model=CostEstimate)
@limiter.limit("60/minute")
async def calculate_cost(  # noqa: role-check -- public cost estimator, rate-limited
    request: Request,
    cost_request: CostCalculationRequest,
    db: AsyncSession = Depends(get_db),
):
    """Calculate the cost for using a resource."""
    try:
        consumables = None
        if cost_request.consumables:
            consumables = [c.model_dump() for c in cost_request.consumables]

        result = await MakerspacePaymentService.calculate_cost(
            db,
            resource_id=cost_request.resource_id,
            duration_hours=cost_request.duration_hours,
            consumables=consumables,
        )
        return CostEstimate(**result)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)) from e


# =============================================================================
# Queue Status (Public)
# =============================================================================


@router.get("/queue", response_model=QueueStatusResponse)
@limiter.limit("60/minute")
async def get_queue_status(
    request: Request,
    resource_id: int | None = Query(None),
    db: AsyncSession = Depends(get_db),
):
    """Get the current job queue status (public view)."""
    jobs = await JobQueueService.get_queue(db, resource_id)

    # Return limited info for public view
    queue = []
    for i, job in enumerate(jobs):
        queue.append(
            QueueJobItem(
                position=i + 1,
                job_number=job.job_number,
                status=job.status.value,
                estimated_time_minutes=job.estimated_print_time_minutes,
                resource_name=job.resource.name if job.resource else None,
                submitted_at=job.created_at.isoformat() if job.created_at else None,
            )
        )

    return QueueStatusResponse(queue=queue, total_jobs=len(queue))
