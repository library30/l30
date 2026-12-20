# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Staff makerspace certification routes: certification types and patron certifications."""

from app.core.logging import get_logger

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from ...core.database import get_db
from ...core.pagination_config import PaginationDefaults
from ...core.rate_limit import limiter
from ...models.makerspace import (
    CertificationStatus,
)
from ...models.user import User
from ...schemas.makerspace import (
    CertificationTypeCreate,
    CertificationTypeUpdate,
    CertificationTypeResponse,
    CertificationResponse,
    CertificationWithDetails,
    StaffCertificationListResponse,
    StaffCertificationListItem,
)
from ...services.makerspace_service import (
    CertificationService,
)
from .dependencies import require_staff

logger = get_logger(__name__)

router = APIRouter()


# =============================================================================
# Certification Type Management
# =============================================================================


@router.post(
    "/certification-types",
    response_model=CertificationTypeResponse,
    status_code=status.HTTP_201_CREATED,
)
@limiter.limit("10/minute")
async def create_certification_type(
    request: Request,
    cert_data: CertificationTypeCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Create a new certification type."""
    cert_type = await CertificationService.create_certification_type(
        db, data=cert_data.model_dump()
    )
    logger.info(f"Certification type created: {cert_type.name} by user {current_user.id}")
    return CertificationTypeResponse.model_validate(cert_type)


@router.put("/certification-types/{type_id}", response_model=CertificationTypeResponse)
@limiter.limit("30/minute")
async def update_certification_type(
    request: Request,
    type_id: int,
    cert_data: CertificationTypeUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Update a certification type."""
    cert_type = await CertificationService.get_certification_type_by_id(db, type_id)
    if not cert_type:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Certification type not found"
        )

    for key, value in cert_data.model_dump(exclude_unset=True).items():
        if value is not None:
            setattr(cert_type, key, value)

    await db.commit()
    await db.refresh(cert_type)
    return CertificationTypeResponse.model_validate(cert_type)


# =============================================================================
# Patron Certification Management
# =============================================================================


@router.get("/certifications", response_model=StaffCertificationListResponse)
@limiter.limit("60/minute")
async def list_certifications(
    request: Request,
    user_id: int | None = Query(None),
    certification_type_id: int | None = Query(None),
    status: CertificationStatus | None = Query(None),
    page: int = Query(1, ge=1),
    per_page: int = Query(
        PaginationDefaults.DEFAULT_PAGE_SIZE, ge=1, le=PaginationDefaults.MAX_PAGE_SIZE
    ),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
) -> StaffCertificationListResponse:
    """List all certifications with filtering."""
    from sqlalchemy import select, func
    from ...models.makerspace import MakerspaceCertification
    from sqlalchemy.orm import selectinload

    query = select(MakerspaceCertification)
    count_query = select(func.count(MakerspaceCertification.id))

    if user_id:
        query = query.where(MakerspaceCertification.user_id == user_id)
        count_query = count_query.where(MakerspaceCertification.user_id == user_id)

    if certification_type_id:
        query = query.where(MakerspaceCertification.certification_type_id == certification_type_id)
        count_query = count_query.where(
            MakerspaceCertification.certification_type_id == certification_type_id
        )

    if status:
        query = query.where(MakerspaceCertification.status == status)
        count_query = count_query.where(MakerspaceCertification.status == status)

    total_result = await db.execute(count_query)
    total = total_result.scalar() or 0

    offset = (page - 1) * per_page
    query = (
        query.options(
            selectinload(MakerspaceCertification.user),
            selectinload(MakerspaceCertification.certification_type),
        )
        .offset(offset)
        .limit(per_page)
        .order_by(MakerspaceCertification.created_at.desc())
    )

    result = await db.execute(query)
    certifications = result.scalars().all()

    items = []
    for cert in certifications:
        cert_data = CertificationResponse.model_validate(cert).model_dump()
        cert_data["certification_type_name"] = (
            cert.certification_type.name if cert.certification_type else None
        )
        cert_data["user_name"] = cert.user.full_name if cert.user else None
        items.append(StaffCertificationListItem(**cert_data))

    return StaffCertificationListResponse(items=items, total=total, page=page, per_page=per_page)


@router.post("/certifications/{user_id}/certify", response_model=CertificationResponse)
@limiter.limit("30/minute")
async def certify_user(
    request: Request,
    user_id: int,
    certification_type_id: int = Query(...),
    notes: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Manually certify a user (staff action)."""
    # Check if user already has this certification
    existing_certs = await CertificationService.get_user_certifications(db, user_id)
    cert_to_update = None

    for cert in existing_certs:
        if cert.certification_type_id == certification_type_id:
            if cert.status == CertificationStatus.active:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST, detail="User is already certified"
                )
            cert_to_update = cert
            break

    if not cert_to_update:
        # Create new certification
        cert_to_update = await CertificationService.start_certification(
            db, user_id, certification_type_id
        )

    certification = await CertificationService.certify_user(
        db, cert_to_update, current_user.id, notes
    )

    logger.info(
        f"User {user_id} certified for type {certification_type_id} by staff {current_user.id}"
    )
    return CertificationResponse.model_validate(certification)


@router.post("/certifications/{certification_id}/suspend")
@limiter.limit("30/minute")
async def suspend_certification(
    request: Request,
    certification_id: int,
    reason: str = Query(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Suspend a certification."""
    certification = await CertificationService.get_certification(db, certification_id)
    if not certification:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Certification not found")

    await CertificationService.suspend_certification(db, certification, current_user.id, reason)

    logger.info(f"Certification {certification_id} suspended by user {current_user.id}")
    return {"message": "Certification suspended"}


@router.post("/certifications/{certification_id}/reinstate")
@limiter.limit("30/minute")
async def reinstate_certification(
    request: Request,
    certification_id: int,
    notes: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Reinstate a suspended certification."""
    certification = await CertificationService.get_certification(db, certification_id)
    if not certification:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Certification not found")

    await CertificationService.reinstate_certification(db, certification, notes)

    logger.info(f"Certification {certification_id} reinstated by user {current_user.id}")
    return {"message": "Certification reinstated"}


@router.get("/certifications/expiring", response_model=list[CertificationWithDetails])
@limiter.limit("60/minute")
async def get_expiring_certifications(
    request: Request,
    days: int = Query(30, ge=1, le=90),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Get certifications expiring within N days."""
    certifications = await CertificationService.check_expiring_certifications(db, days)

    results = []
    for cert in certifications:
        c_dict = CertificationResponse.model_validate(cert).model_dump()
        c_dict["certification_type_name"] = (
            cert.certification_type.name if cert.certification_type else None
        )
        c_dict["user_name"] = cert.user.full_name if cert.user else None
        results.append(CertificationWithDetails(**c_dict))

    return results
