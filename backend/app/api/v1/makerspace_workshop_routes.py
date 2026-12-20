# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Makerspace workshop routes."""

from app.core.logging import get_logger
from datetime import date, datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from ...core.database import get_db
from ...core.pagination_config import PaginationDefaults
from ...core.shortcuts import get_or_404
from ...core.rate_limit import limiter
from ...models.makerspace import (
    PaymentStatus,
    WorkshopStatus,
    MakerspaceRegistrationStatus,
    MakerspaceWorkshop,
    WorkshopRegistration,
)
from ...models.user import User
from ...schemas.makerspace import (
    WorkshopSummary,
    WorkshopResponse,
    WorkshopWithDetails,
    WorkshopRegistrationCreate,
    WorkshopRegistrationResponse,
    MyWorkshopRegistration,
    PaginatedWorkshopSummaryResponse,
    WorkshopLevel,
)
from .auth import get_current_user

logger = get_logger(__name__)

router = APIRouter()


# =============================================================================
# Workshop Endpoints
# =============================================================================


@router.get("/workshops", response_model=PaginatedWorkshopSummaryResponse)
@limiter.limit("60/minute")
async def list_workshops(
    request: Request,
    skill_level: WorkshopLevel | None = Query(None),
    is_certification_training: bool | None = Query(None),
    start_date: date | None = Query(None),
    end_date: date | None = Query(None),
    page: int = Query(1, ge=1),
    per_page: int = Query(
        PaginationDefaults.DEFAULT_PAGE_SIZE, ge=1, le=PaginationDefaults.MAX_PAGE_SIZE
    ),
    db: AsyncSession = Depends(get_db),
):
    """List upcoming published workshops."""
    from sqlalchemy import select, func

    query = select(MakerspaceWorkshop).where(MakerspaceWorkshop.status == WorkshopStatus.published)

    if skill_level:
        query = query.where(MakerspaceWorkshop.skill_level == skill_level)

    if is_certification_training is not None:
        query = query.where(
            MakerspaceWorkshop.is_certification_training == is_certification_training
        )

    # Default to showing future workshops
    if start_date:
        query = query.where(
            MakerspaceWorkshop.start_time
            >= datetime.combine(start_date, datetime.min.time()).replace(tzinfo=timezone.utc)
        )
    else:
        query = query.where(MakerspaceWorkshop.start_time >= datetime.now(timezone.utc))

    if end_date:
        query = query.where(
            MakerspaceWorkshop.start_time
            <= datetime.combine(end_date, datetime.max.time()).replace(tzinfo=timezone.utc)
        )

    # Get total count
    count_query = select(func.count()).select_from(query.subquery())
    total_result = await db.execute(count_query)
    total = total_result.scalar()

    # Add pagination and ordering
    query = query.order_by(MakerspaceWorkshop.start_time.asc())
    query = query.offset((page - 1) * per_page).limit(per_page)

    result = await db.execute(query)
    workshops = result.scalars().all()

    items = []
    for w in workshops:
        spots_remaining = max(0, w.max_participants - w.current_participants)
        items.append(
            WorkshopSummary(
                id=w.id,
                title=w.title,
                short_description=w.short_description,
                start_time=w.start_time,
                end_time=w.end_time,
                location=w.location,
                is_virtual=w.is_virtual,
                skill_level=w.skill_level,
                fee=w.fee,
                max_participants=w.max_participants,
                current_participants=w.current_participants,
                spots_remaining=spots_remaining,
                is_full=spots_remaining == 0,
                has_waitlist=w.allow_waitlist and w.waitlist_count > 0,
                waitlist_count=w.waitlist_count,
                is_certification_training=w.is_certification_training,
                certification_type_id=w.certification_type_id,
                instructor_name=w.instructor_name,
                image_url=w.image_url,
                tags=w.tags,
                status=w.status,
            )
        )

    return PaginatedWorkshopSummaryResponse(items=items, total=total, page=page, per_page=per_page)


@router.get("/workshops/{workshop_id}", response_model=WorkshopWithDetails)
@limiter.limit("120/minute")
async def get_workshop(
    request: Request,
    workshop_id: int,
    db: AsyncSession = Depends(get_db),
):
    """Get details of a specific workshop."""
    from sqlalchemy import select
    from sqlalchemy.orm import selectinload

    result = await db.execute(
        select(MakerspaceWorkshop)
        .options(
            selectinload(MakerspaceWorkshop.certification_type),
            selectinload(MakerspaceWorkshop.instructor),
            selectinload(MakerspaceWorkshop.room),
        )
        .where(MakerspaceWorkshop.id == workshop_id)
    )
    workshop = result.scalar_one_or_none()

    if not workshop:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workshop not found")

    if workshop.status == WorkshopStatus.draft:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workshop not found")

    spots_remaining = max(0, workshop.max_participants - workshop.current_participants)
    is_full = spots_remaining == 0

    # Check if registration is open
    now = datetime.now(timezone.utc)
    is_registration_open = (
        (workshop.registration_opens_at is None or workshop.registration_opens_at <= now)
        and (workshop.registration_closes_at is None or workshop.registration_closes_at > now)
        and workshop.start_time > now
    )

    response = WorkshopWithDetails(
        **WorkshopResponse.model_validate(workshop).model_dump(),
        certification_type_name=workshop.certification_type.name
        if workshop.certification_type
        else None,
        instructor_user_name=workshop.instructor.full_name if workshop.instructor else None,
        room_name=workshop.room.name if workshop.room else None,
        spots_remaining=spots_remaining,
        is_full=is_full,
        is_registration_open=is_registration_open,
    )

    return response


@router.post(
    "/workshops/{workshop_id}/register",
    response_model=WorkshopRegistrationResponse,
    status_code=status.HTTP_201_CREATED,
)
@limiter.limit("10/minute")
async def register_for_workshop(
    request: Request,
    workshop_id: int,
    registration_data: WorkshopRegistrationCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Register for a workshop."""
    from sqlalchemy import select, func

    # Get workshop
    workshop = await get_or_404(db, MakerspaceWorkshop, workshop_id, "Workshop not found")

    if workshop.status != WorkshopStatus.published:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Workshop is not accepting registrations",
        )

    # Check if registration is open
    now = datetime.now(timezone.utc)
    if workshop.registration_opens_at and workshop.registration_opens_at > now:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Registration has not opened yet"
        )

    if workshop.registration_closes_at and workshop.registration_closes_at < now:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Registration is closed"
        )

    if workshop.start_time < now:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Workshop has already started"
        )

    # Check if already registered
    existing = await db.execute(
        select(WorkshopRegistration)
        .where(WorkshopRegistration.workshop_id == workshop_id)
        .where(WorkshopRegistration.user_id == current_user.id)
        .where(WorkshopRegistration.status.notin_([MakerspaceRegistrationStatus.cancelled]))
    )
    if existing.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Already registered for this workshop"
        )

    # Check capacity
    is_full = workshop.current_participants >= workshop.max_participants
    is_waitlisted = False
    waitlist_position = None

    if is_full:
        if not workshop.allow_waitlist:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Workshop is full")
        is_waitlisted = True

        # Get waitlist position
        waitlist_count_result = await db.execute(
            select(func.count(WorkshopRegistration.id))
            .where(WorkshopRegistration.workshop_id == workshop_id)
            .where(WorkshopRegistration.status == MakerspaceRegistrationStatus.waitlisted)
        )
        waitlist_position = waitlist_count_result.scalar() + 1

    # Create registration
    registration = WorkshopRegistration(
        workshop_id=workshop_id,
        user_id=current_user.id,
        status=MakerspaceRegistrationStatus.waitlisted
        if is_waitlisted
        else MakerspaceRegistrationStatus.registered,
        waitlist_position=waitlist_position,
        contact_email=registration_data.contact_email or current_user.email,
        contact_phone=registration_data.contact_phone,
        notes=registration_data.notes,
        payment_status=PaymentStatus.pending if workshop.fee > 0 else PaymentStatus.waived,
    )
    db.add(registration)

    # Update workshop counts
    if is_waitlisted:
        workshop.waitlist_count += 1
    else:
        workshop.current_participants += 1

    await db.commit()
    await db.refresh(registration)

    # Send confirmation notification
    from ...services.makerspace_notification_service import MakerspaceNotificationService

    registration.user = current_user
    registration.workshop = workshop
    await MakerspaceNotificationService.notify_workshop_registration(
        db, registration, is_waitlisted
    )

    logger.info(
        f"User {current_user.id} registered for workshop {workshop_id} (waitlisted: {is_waitlisted})"
    )
    return WorkshopRegistrationResponse.model_validate(registration)


@router.get("/my/workshops", response_model=list[MyWorkshopRegistration])
@limiter.limit("60/minute")
async def get_my_workshop_registrations(
    request: Request,
    include_past: bool = Query(False),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get current user's workshop registrations."""
    from sqlalchemy import select
    from sqlalchemy.orm import selectinload

    query = (
        select(WorkshopRegistration)
        .options(selectinload(WorkshopRegistration.workshop))
        .where(WorkshopRegistration.user_id == current_user.id)
    )

    if not include_past:
        query = query.join(MakerspaceWorkshop).where(
            MakerspaceWorkshop.start_time >= datetime.now(timezone.utc)
        )

    query = query.order_by(WorkshopRegistration.created_at.desc())

    result = await db.execute(query)
    registrations = result.scalars().all()

    return [
        MyWorkshopRegistration(
            registration_id=r.id,
            workshop_id=r.workshop_id,
            workshop_title=r.workshop.title if r.workshop else "Unknown",
            workshop_start_time=r.workshop.start_time if r.workshop else datetime.now(timezone.utc),
            workshop_end_time=r.workshop.end_time if r.workshop else datetime.now(timezone.utc),
            workshop_location=r.workshop.location if r.workshop else None,
            is_virtual=r.workshop.is_virtual if r.workshop else False,
            virtual_meeting_url=r.workshop.virtual_meeting_url if r.workshop else None,
            status=r.status,
            waitlist_position=r.waitlist_position,
            is_waitlisted=r.status == MakerspaceRegistrationStatus.waitlisted,
            confirmation_sent=r.confirmation_sent_at is not None,
            reminder_sent=r.reminder_sent_at is not None,
        )
        for r in registrations
    ]


@router.delete("/workshops/{workshop_id}/registration", status_code=status.HTTP_204_NO_CONTENT)
@limiter.limit("10/minute")
async def cancel_workshop_registration(
    request: Request,
    workshop_id: int,
    reason: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Cancel a workshop registration."""
    from sqlalchemy import select

    result = await db.execute(
        select(WorkshopRegistration)
        .where(WorkshopRegistration.workshop_id == workshop_id)
        .where(WorkshopRegistration.user_id == current_user.id)
        .where(WorkshopRegistration.status.notin_([MakerspaceRegistrationStatus.cancelled]))
    )
    registration = result.scalar_one_or_none()

    if not registration:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Registration not found")

    # Get workshop
    workshop_result = await db.execute(
        select(MakerspaceWorkshop).where(MakerspaceWorkshop.id == workshop_id)
    )
    workshop = workshop_result.scalar_one_or_none()

    was_waitlisted = registration.status == MakerspaceRegistrationStatus.waitlisted

    # Update registration
    registration.status = MakerspaceRegistrationStatus.cancelled
    registration.cancelled_at = datetime.now(timezone.utc)
    registration.cancellation_reason = reason

    # Update workshop counts
    if workshop:
        if was_waitlisted:
            workshop.waitlist_count = max(0, workshop.waitlist_count - 1)
        else:
            workshop.current_participants = max(0, workshop.current_participants - 1)

            # Promote from waitlist if someone is waiting
            if workshop.waitlist_count > 0:
                waitlist_result = await db.execute(
                    select(WorkshopRegistration)
                    .where(WorkshopRegistration.workshop_id == workshop_id)
                    .where(WorkshopRegistration.status == MakerspaceRegistrationStatus.waitlisted)
                    .order_by(WorkshopRegistration.waitlist_position)
                    .limit(1)
                )
                next_in_line = waitlist_result.scalar_one_or_none()

                if next_in_line:
                    next_in_line.status = MakerspaceRegistrationStatus.registered
                    next_in_line.waitlist_position = None
                    workshop.current_participants += 1
                    workshop.waitlist_count -= 1

                    # Notify the promoted user
                    from ...services.makerspace_notification_service import (
                        MakerspaceNotificationService,
                    )

                    next_in_line.workshop = workshop
                    await MakerspaceNotificationService.notify_workshop_registration(
                        db, next_in_line, False
                    )

    await db.commit()

    logger.info(f"User {current_user.id} cancelled registration for workshop {workshop_id}")
    return None
