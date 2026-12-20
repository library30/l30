# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""
Staff makerspace management API routes.

Staff endpoints for:
- Managing resources
- Managing certifications
- Queue management
- Consumables inventory
- Safety incidents
- Maintenance scheduling
- Reports
"""

from app.core.logging import get_logger

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from ...core.database import get_db
from ...core.pagination_config import PaginationDefaults
from ...core.rate_limit import limiter
from ...models.makerspace import (
    ResourceType,
    ResourceStatus,
)
from ...models.user import User
from ...schemas.makerspace import (
    MakerspaceResourceCreate,
    MakerspaceResourceUpdate,
    MakerspaceResourceResponse,
    StaffResourceListResponse,
)
from ...services.makerspace_service import (
    MakerspaceResourceService,
)
from .dependencies import require_staff

logger = get_logger(__name__)
from .staff_makerspace_certification_routes import router as certification_router
from .staff_makerspace_reservation_routes import router as reservation_router
from .staff_makerspace_job_routes import router as job_router
from .staff_makerspace_operations_routes import router as operations_router
from .staff_makerspace_payment_routes import router as payment_router

router = APIRouter(prefix="/staff/makerspace", tags=["staff-makerspace"])


# =============================================================================
# Resource Management
# =============================================================================


@router.get("/resources", response_model=StaffResourceListResponse)
@limiter.limit("60/minute")
async def list_all_resources(
    request: Request,
    resource_type: ResourceType | None = Query(None),
    status: ResourceStatus | None = Query(None),
    is_active: bool | None = Query(None),
    page: int = Query(1, ge=1),
    per_page: int = Query(
        PaginationDefaults.DEFAULT_PAGE_SIZE, ge=1, le=PaginationDefaults.MAX_PAGE_SIZE
    ),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
) -> StaffResourceListResponse:
    """List all resources (including inactive)."""
    resources, total = await MakerspaceResourceService.get_all(
        db,
        resource_type=resource_type,
        status=status,
        is_active=is_active,
        page=page,
        per_page=per_page,
    )

    return StaffResourceListResponse(
        items=[MakerspaceResourceResponse.model_validate(r) for r in resources],
        total=total,
        page=page,
        per_page=per_page,
    )


@router.post(
    "/resources", response_model=MakerspaceResourceResponse, status_code=status.HTTP_201_CREATED
)
@limiter.limit("10/minute")
async def create_resource(
    request: Request,
    resource_data: MakerspaceResourceCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Create a new resource."""
    resource = await MakerspaceResourceService.create(
        db, data=resource_data.model_dump(), created_by_id=current_user.id
    )
    logger.info(f"Resource created: {resource.name} by user {current_user.id}")
    return MakerspaceResourceResponse.model_validate(resource)


@router.put("/resources/{resource_id}", response_model=MakerspaceResourceResponse)
@limiter.limit("30/minute")
async def update_resource(
    request: Request,
    resource_id: int,
    resource_data: MakerspaceResourceUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Update a resource."""
    resource = await MakerspaceResourceService.get_by_id(db, resource_id)
    if not resource:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Resource not found")

    resource = await MakerspaceResourceService.update(
        db, resource, data=resource_data.model_dump(exclude_unset=True)
    )
    logger.info(f"Resource updated: {resource.name} by user {current_user.id}")
    return MakerspaceResourceResponse.model_validate(resource)


@router.patch("/resources/{resource_id}/status", response_model=MakerspaceResourceResponse)
@limiter.limit("30/minute")
async def update_resource_status(
    request: Request,
    resource_id: int,
    status: ResourceStatus = Query(...),
    notes: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Update resource status."""
    resource = await MakerspaceResourceService.get_by_id(db, resource_id)
    if not resource:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Resource not found")

    resource = await MakerspaceResourceService.update_status(db, resource, status, notes)
    logger.info(f"Resource {resource.name} status changed to {status} by user {current_user.id}")
    return MakerspaceResourceResponse.model_validate(resource)


# Keep extracted route groups at the end to preserve FastAPI match order.
router.include_router(certification_router)
router.include_router(reservation_router)
router.include_router(job_router)
router.include_router(operations_router)
router.include_router(payment_router)
