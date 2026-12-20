# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Reading program log entry and progress routes."""

from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from ...core.database import get_db
from ...core.shortcuts import get_or_404
from ...models.reading import (
    ReadingAchievement,
    ReadingLogEntry,
    ReadingProgram,
    ReadingRegistration,
)
from ...models.user import User
from ...schemas.reading import (
    ProgramProgressResponse,
    ReadingAchievementResponse,
    ReadingLogEntryCreate,
    ReadingLogEntryResponse,
    ReadingProgramResponse,
    ReadingRegistrationResponse,
)
from .auth import get_current_user
from .dependencies import is_staff_or_admin
from .reading_program_helpers import _validate_log_entry_context

router = APIRouter()


# ============================================================================
# Reading Log Entries
# ============================================================================


@router.post(
    "/log-entries", response_model=ReadingLogEntryResponse, status_code=status.HTTP_201_CREATED
)
async def create_log_entry(
    entry: ReadingLogEntryCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Log reading activity for a program registration."""
    await _validate_log_entry_context(entry, db, current_user)

    db_entry = ReadingLogEntry(**entry.model_dump())

    db.add(db_entry)
    await db.commit()
    await db.refresh(db_entry)

    from ...services.reading_program_notifications_service import (
        try_send_progress_nudge_safe,
    )

    await try_send_progress_nudge_safe(db, db_entry.registration_id)

    return ReadingLogEntryResponse.model_validate(db_entry)


@router.get("/log-entries/my", response_model=List[ReadingLogEntryResponse])
async def get_my_log_entries(
    registration_id: Optional[int] = Query(None, description="Filter by registration"),
    limit: int = Query(50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get current user's reading log entries."""

    # Get user's registrations
    reg_result = await db.execute(
        select(ReadingRegistration.id).where(ReadingRegistration.user_id == current_user.id)
    )
    user_registration_ids = [r[0] for r in reg_result.all()]

    if not user_registration_ids:
        return []

    query = select(ReadingLogEntry).where(
        ReadingLogEntry.registration_id.in_(user_registration_ids)
    )

    if registration_id:
        if registration_id not in user_registration_ids:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN, detail="Not your registration"
            )
        query = query.where(ReadingLogEntry.registration_id == registration_id)

    query = query.order_by(ReadingLogEntry.logged_at.desc()).limit(limit)

    result = await db.execute(query)
    entries = result.scalars().all()

    return [ReadingLogEntryResponse.model_validate(e) for e in entries]


@router.get("/progress/{registration_id}", response_model=ProgramProgressResponse)
async def get_program_progress(
    registration_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get detailed progress for a program registration."""

    # Get registration
    registration = await get_or_404(
        db, ReadingRegistration, registration_id, "Registration not found"
    )

    # Check access
    is_staff = is_staff_or_admin(current_user)
    if not is_staff and registration.user_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Cannot view other users' progress"
        )

    # Get program
    program_result = await db.execute(
        select(ReadingProgram).where(ReadingProgram.id == registration.program_id)
    )
    program = program_result.scalar_one_or_none()

    # Get log entries
    entries_result = await db.execute(
        select(ReadingLogEntry)
        .where(ReadingLogEntry.registration_id == registration_id)
        .order_by(ReadingLogEntry.logged_at.desc())
    )
    log_entries = entries_result.scalars().all()

    # Get achievements
    achievements_result = await db.execute(
        select(ReadingAchievement).where(
            and_(
                ReadingAchievement.user_id == registration.user_id,
                ReadingAchievement.program_id == registration.program_id,
            )
        )
    )
    achievements = achievements_result.scalars().all()

    # Calculate summary stats
    total_minutes = sum(e.minutes_read for e in log_entries)
    total_books = sum(e.books_read for e in log_entries)
    total_pages = sum(e.pages_read for e in log_entries)
    days_participated = len(set(e.logged_at.date() for e in log_entries))

    # Calculate completion percentage
    completion = 0.0
    if registration.goal_target and registration.goal_target > 0 and program:
        if program.reading_goal_type == "minutes":
            completion = (total_minutes / registration.goal_target) * 100
        elif program.reading_goal_type == "books":
            completion = (total_books / registration.goal_target) * 100
        elif program.reading_goal_type == "pages":
            completion = (total_pages / registration.goal_target) * 100

    return ProgramProgressResponse(
        registration=ReadingRegistrationResponse.model_validate(registration),
        program=ReadingProgramResponse.model_validate(program),
        log_entries=[ReadingLogEntryResponse.model_validate(e) for e in log_entries],
        achievements=[ReadingAchievementResponse.model_validate(a) for a in achievements],
        total_minutes=total_minutes,
        total_books=total_books,
        total_pages=total_pages,
        days_participated=days_participated,
        completion_percentage=min(round(completion, 2), 100.0),
    )
