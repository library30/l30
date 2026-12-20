# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Simplified reading program routes for patrons (join, log, my programs)."""

from datetime import date
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import Date, and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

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
    ReadingLogEntryResponse,
    ReadingRegistrationResponse,
)
from .auth import get_current_user
from pydantic import BaseModel

router = APIRouter()


# ============================================================================
# Simplified Convenience Endpoints (Upgrade 4)
# ============================================================================


class JoinProgramRequest(BaseModel):
    program_id: int


class LogReadingRequest(BaseModel):
    program_id: int
    book_title: Optional[str] = None
    pages_read: int = 0
    reading_minutes: int = 0
    notes: Optional[str] = None


class ProgressResponseWithProgram(BaseModel):
    program_id: int
    program_name: str
    registration_id: int
    total_minutes: int
    total_books: int
    total_pages: int
    progress_percentage: float
    goal_target: Optional[int]
    days_participated: int


@router.post(
    "/join", response_model=ReadingRegistrationResponse, status_code=status.HTTP_201_CREATED
)
async def join_reading_program(
    request: JoinProgramRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Join a reading program (simplified endpoint).
    Takes only program_id and joins the authenticated user.
    """
    # Check if program exists
    program = await get_or_404(db, ReadingProgram, request.program_id, "Program not found")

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
                ReadingRegistration.program_id == request.program_id,
            )
        )
    )
    existing = existing_result.scalar_one_or_none()

    if existing:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Already registered for this program"
        )

    # Create registration with default goal if program has a goal value
    goal_target = program.reading_goal_value if program.reading_goal_value else None

    db_registration = ReadingRegistration(
        user_id=current_user.id,
        program_id=request.program_id,
        goal_target=goal_target,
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


@router.get("/my-programs", response_model=List[ProgressResponseWithProgram])
async def get_my_programs(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Get all reading programs user is enrolled in with progress summary.
    Returns progress information for each enrolled program.
    """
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

    # Fetch all stats in a single query with GROUP BY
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

        # Count unique days with entries
        days_result = await db.execute(
            select(func.count(func.distinct(func.cast(ReadingLogEntry.logged_at, Date)))).where(
                ReadingLogEntry.registration_id == reg.id
            )
        )
        days_participated = days_result.scalar() or 0

        responses.append(
            ProgressResponseWithProgram(
                program_id=reg.program.id,
                program_name=reg.program.name,
                registration_id=reg.id,
                total_minutes=total_minutes,
                total_books=total_books,
                total_pages=total_pages,
                progress_percentage=min(round(progress, 2), 100.0),
                goal_target=reg.goal_target,
                days_participated=days_participated,
            )
        )

    return responses


@router.get("/progress", response_model=List[ProgressResponseWithProgram])
async def get_reading_progress(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Get reading progress for all enrolled programs.
    Alias for /my-programs endpoint with same functionality.
    """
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

    # Fetch all stats in a single query with GROUP BY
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

        # Count unique days with entries
        days_result = await db.execute(
            select(func.count(func.distinct(func.cast(ReadingLogEntry.logged_at, Date)))).where(
                ReadingLogEntry.registration_id == reg.id
            )
        )
        days_participated = days_result.scalar() or 0

        responses.append(
            ProgressResponseWithProgram(
                program_id=reg.program.id,
                program_name=reg.program.name,
                registration_id=reg.id,
                total_minutes=total_minutes,
                total_books=total_books,
                total_pages=total_pages,
                progress_percentage=min(round(progress, 2), 100.0),
                goal_target=reg.goal_target,
                days_participated=days_participated,
            )
        )

    return responses


@router.post(
    "/log-reading", response_model=ReadingLogEntryResponse, status_code=status.HTTP_201_CREATED
)
async def log_reading(
    request: LogReadingRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Log reading activity for a program (simplified endpoint).
    Takes program_id, book_title, pages_read, reading_minutes, and notes.
    Automatically finds the user's registration for the program.
    """
    # Find user's registration for this program
    reg_result = await db.execute(
        select(ReadingRegistration).where(
            and_(
                ReadingRegistration.user_id == current_user.id,
                ReadingRegistration.program_id == request.program_id,
            )
        )
    )
    registration = reg_result.scalar_one_or_none()

    if not registration:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="You are not registered for this program",
        )

    # Get the program and validate it's still accepting entries
    program = await get_or_404(db, ReadingProgram, request.program_id, "Program not found")

    if not program.is_active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="This program is no longer active"
        )

    today = date.today()
    if today < program.start_date:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"This program hasn't started yet. Logging opens on {program.start_date.isoformat()}",
        )
    if today > program.end_date:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This program has ended and is no longer accepting reading logs",
        )

    # Validate reading data
    if request.pages_read < 0 or request.pages_read > 10000:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="pages_read must be between 0 and 10000",
        )

    if request.reading_minutes < 0 or request.reading_minutes > 120:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="reading_minutes must be between 0 and 120",
        )

    # Create log entry - count as 1 book if pages or minutes logged
    books_read = 1 if (request.pages_read > 0 or request.reading_minutes > 0) else 0

    db_entry = ReadingLogEntry(
        registration_id=registration.id,
        books_read=books_read,
        minutes_read=request.reading_minutes,
        pages_read=request.pages_read,
        title=request.book_title,
        notes=request.notes,
    )

    db.add(db_entry)
    await db.commit()
    await db.refresh(db_entry)

    from ...services.reading_program_notifications_service import (
        try_send_progress_nudge_safe,
    )

    await try_send_progress_nudge_safe(db, db_entry.registration_id)

    return ReadingLogEntryResponse.model_validate(db_entry)


@router.get("/join")
async def get_join(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get a join dashboard of active programs and user registration state."""
    today = date.today()

    programs_result = await db.execute(
        select(ReadingProgram)
        .where(
            and_(
                ReadingProgram.is_active.is_(True),
                ReadingProgram.start_date <= today,
                ReadingProgram.end_date >= today,
            )
        )
        .order_by(ReadingProgram.start_date.asc(), ReadingProgram.id.asc())
    )
    programs = programs_result.scalars().all()

    reg_result = await db.execute(
        select(ReadingRegistration.program_id, ReadingRegistration.id).where(
            ReadingRegistration.user_id == current_user.id
        )
    )
    registrations = {program_id: reg_id for program_id, reg_id in reg_result.all()}

    return {
        "available_programs": [
            {
                "program_id": program.id,
                "name": program.name,
                "description": program.description,
                "program_type": str(program.program_type) if program.program_type else None,
                "age_group": program.age_group,
                "reading_goal_type": program.reading_goal_type,
                "reading_goal_value": program.reading_goal_value,
                "start_date": program.start_date.isoformat(),
                "end_date": program.end_date.isoformat(),
                "already_joined": program.id in registrations,
                "registration_id": registrations.get(program.id),
            }
            for program in programs
        ],
        "total_available": len(programs),
    }


@router.get("/log-entries")
async def get_log_entries(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get the current user's recent reading log entries across registrations."""
    reg_ids_result = await db.execute(
        select(ReadingRegistration.id).where(ReadingRegistration.user_id == current_user.id)
    )
    registration_ids = [rid for (rid,) in reg_ids_result.all()]

    if not registration_ids:
        return {"entries": [], "total": 0}

    entries_result = await db.execute(
        select(ReadingLogEntry)
        .where(ReadingLogEntry.registration_id.in_(registration_ids))
        .order_by(ReadingLogEntry.logged_at.desc())
        .limit(20)
    )
    entries = entries_result.scalars().all()

    return {
        "entries": [
            ReadingLogEntryResponse.model_validate(entry).model_dump(mode="json")
            for entry in entries
        ],
        "total": len(entries),
    }


@router.get("/log-entries-with-achievements")
async def get_log_entries_with_achievements(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get recent log entries with achievement summary for the current user."""
    reg_ids_result = await db.execute(
        select(ReadingRegistration.id, ReadingRegistration.program_id).where(
            ReadingRegistration.user_id == current_user.id
        )
    )
    registrations = reg_ids_result.all()
    registration_ids = [rid for rid, _ in registrations]

    if not registration_ids:
        return {"entries": [], "achievements": [], "totals": {"entries": 0, "achievements": 0}}

    entries_result = await db.execute(
        select(ReadingLogEntry)
        .where(ReadingLogEntry.registration_id.in_(registration_ids))
        .order_by(ReadingLogEntry.logged_at.desc())
        .limit(20)
    )
    entries = entries_result.scalars().all()

    program_ids = [pid for _, pid in registrations]
    achievements_result = await db.execute(
        select(ReadingAchievement)
        .where(
            and_(
                ReadingAchievement.user_id == current_user.id,
                ReadingAchievement.program_id.in_(program_ids),
            )
        )
        .order_by(ReadingAchievement.unlocked_at.desc())
    )
    achievements = achievements_result.scalars().all()

    return {
        "entries": [
            ReadingLogEntryResponse.model_validate(entry).model_dump(mode="json")
            for entry in entries
        ],
        "achievements": [
            {
                "badge_id": achievement.badge_id,
                "badge_name": achievement.badge_name,
                "badge_description": achievement.badge_description,
                "program_id": achievement.program_id,
                "unlocked_at": achievement.unlocked_at.isoformat(),
            }
            for achievement in achievements
        ],
        "totals": {"entries": len(entries), "achievements": len(achievements)},
    }


@router.get("/log-reading")
async def get_log_reading(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get metadata for logging reading activity."""
    return {
        "required_fields": ["program_id"],
        "optional_fields": ["book_title", "pages_read", "reading_minutes", "notes"],
        "validation": {
            "pages_read": {"min": 0, "max": 10000},
            "reading_minutes": {"min": 0, "max": 120},
        },
        "message": "Use POST /reading-programs/log-reading to submit reading activity.",
    }
