# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Reading program registration routes."""

from datetime import date
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from ...core.database import get_db
from ...core.shortcuts import get_or_404
from ...core.rate_limit import limiter
from ...models.reading import (
    ReadingLogEntry,
    ReadingProgram,
    ReadingRegistration,
)
from ...models.user import User
from ...schemas.reading import (
    ReadingRegistrationCreate,
    ReadingRegistrationResponse,
)
from .auth import get_current_user
from .dependencies import check_staff_access
from pydantic import BaseModel

router = APIRouter()


# ============================================================================
# Registrations
# ============================================================================


class PaginatedRegistrationsResponse(BaseModel):
    items: List[ReadingRegistrationResponse]
    total: int
    limit: int
    offset: int


@router.get("/registrations", response_model=PaginatedRegistrationsResponse)
@limiter.limit("60/minute")
async def list_registrations(
    request: Request,
    program_id: Optional[int] = Query(None, description="Filter by program ID"),
    limit: int = Query(50, ge=1, le=100, description="Maximum number of registrations to return"),
    offset: int = Query(0, ge=0, description="Number of registrations to skip"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    List all registrations (staff only).
    Patrons can only see their own registrations via /registrations/my.
    """
    check_staff_access(current_user)

    # Build filter conditions
    conditions = []
    if program_id:
        conditions.append(ReadingRegistration.program_id == program_id)

    # Get total count
    count_query = select(func.count(ReadingRegistration.id))
    if conditions:
        count_query = count_query.where(*conditions)
    total_result = await db.execute(count_query)
    total = total_result.scalar() or 0

    # Get paginated registrations
    query = select(ReadingRegistration).options(selectinload(ReadingRegistration.program))
    if conditions:
        query = query.where(*conditions)
    query = query.order_by(ReadingRegistration.registered_at.desc()).offset(offset).limit(limit)

    result = await db.execute(query)
    registrations = result.scalars().all()

    if not registrations:
        return PaginatedRegistrationsResponse(items=[], total=total, limit=limit, offset=offset)

    # Get all registration IDs for batch stats query
    reg_ids = [reg.id for reg in registrations]

    # Batch query for reading stats
    stats_result = await db.execute(
        select(
            ReadingLogEntry.registration_id,
            func.sum(ReadingLogEntry.minutes_read),
            func.sum(ReadingLogEntry.books_read),
            func.sum(ReadingLogEntry.pages_read),
        )
        .where(ReadingLogEntry.registration_id.in_(reg_ids))
        .group_by(ReadingLogEntry.registration_id)
    )
    stats_by_reg = {}
    for row in stats_result.all():
        reg_id, minutes, books, pages = row
        stats_by_reg[reg_id] = {
            "minutes": int(minutes) if minutes else 0,
            "books": int(books) if books else 0,
            "pages": int(pages) if pages else 0,
        }

    # Build responses
    responses = []
    for reg in registrations:
        stats = stats_by_reg.get(reg.id, {"minutes": 0, "books": 0, "pages": 0})
        total_minutes = stats["minutes"]
        total_books = stats["books"]
        total_pages = stats["pages"]

        # Calculate progress percentage
        progress = 0.0
        if reg.goal_target and reg.goal_target > 0 and reg.program:
            if reg.program.reading_goal_type == "minutes":
                progress = (total_minutes / reg.goal_target) * 100
            elif reg.program.reading_goal_type == "books":
                progress = (total_books / reg.goal_target) * 100
            elif reg.program.reading_goal_type == "pages":
                progress = (total_pages / reg.goal_target) * 100

        response = ReadingRegistrationResponse.model_validate(reg)
        response.total_minutes = total_minutes
        response.total_books = total_books
        response.total_pages = total_pages
        response.progress_percentage = min(round(progress, 2), 100.0)
        responses.append(response)

    return PaginatedRegistrationsResponse(
        items=responses,
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post(
    "/registrations",
    response_model=ReadingRegistrationResponse,
    status_code=status.HTTP_201_CREATED,
)
async def register_for_program(
    registration: ReadingRegistrationCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Register current user for a reading program."""

    # Check if program exists
    program = await get_or_404(db, ReadingProgram, registration.program_id, "Program not found")

    if not program.is_active:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Program is not active")

    # Check if registration is within program dates
    today = date.today()
    if today < program.start_date:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Registration opens on {program.start_date.isoformat()}",
        )
    if today > program.end_date:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This program has ended and is no longer accepting registrations",
        )

    # Check if already registered
    existing_result = await db.execute(
        select(ReadingRegistration).where(
            and_(
                ReadingRegistration.user_id == current_user.id,
                ReadingRegistration.program_id == registration.program_id,
            )
        )
    )
    existing = existing_result.scalar_one_or_none()

    if existing:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Already registered for this program"
        )

    db_registration = ReadingRegistration(
        user_id=current_user.id,
        program_id=registration.program_id,
        goal_target=registration.goal_target,
    )

    db.add(db_registration)
    await db.commit()
    await db.refresh(db_registration)

    response = ReadingRegistrationResponse.model_validate(db_registration)
    response.total_minutes = 0
    response.total_books = 0
    response.total_pages = 0
    response.progress_percentage = 0.0

    return response


@router.get("/registrations/my", response_model=List[ReadingRegistrationResponse])
async def get_my_registrations(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get current user's program registrations."""

    # Eagerly load program to avoid N+1 queries
    result = await db.execute(
        select(ReadingRegistration)
        .options(selectinload(ReadingRegistration.program))
        .where(ReadingRegistration.user_id == current_user.id)
        .order_by(ReadingRegistration.registered_at.desc())
    )
    registrations = result.scalars().all()

    if not registrations:
        return []

    # Get all registration IDs
    reg_ids = [reg.id for reg in registrations]

    # Fetch all stats in a single query with GROUP BY (fixes N+1)
    stats_result = await db.execute(
        select(
            ReadingLogEntry.registration_id,
            func.sum(ReadingLogEntry.minutes_read),
            func.sum(ReadingLogEntry.books_read),
            func.sum(ReadingLogEntry.pages_read),
        )
        .where(ReadingLogEntry.registration_id.in_(reg_ids))
        .group_by(ReadingLogEntry.registration_id)
    )
    # Build stats lookup dict
    stats_by_reg = {}
    for row in stats_result.all():
        reg_id, minutes, books, pages = row
        stats_by_reg[reg_id] = {
            "minutes": int(minutes) if minutes else 0,
            "books": int(books) if books else 0,
            "pages": int(pages) if pages else 0,
        }

    responses = []
    for reg in registrations:
        # Get stats from pre-fetched lookup
        stats = stats_by_reg.get(reg.id, {"minutes": 0, "books": 0, "pages": 0})
        total_minutes = stats["minutes"]
        total_books = stats["books"]
        total_pages = stats["pages"]

        # Calculate progress percentage using eagerly loaded program
        progress = 0.0
        if reg.goal_target and reg.goal_target > 0 and reg.program:
            if reg.program.reading_goal_type == "minutes":
                progress = (total_minutes / reg.goal_target) * 100
            elif reg.program.reading_goal_type == "books":
                progress = (total_books / reg.goal_target) * 100
            elif reg.program.reading_goal_type == "pages":
                progress = (total_pages / reg.goal_target) * 100

        response = ReadingRegistrationResponse.model_validate(reg)
        response.total_minutes = total_minutes
        response.total_books = total_books
        response.total_pages = total_pages
        response.progress_percentage = min(round(progress, 2), 100.0)

        responses.append(response)

    return responses
