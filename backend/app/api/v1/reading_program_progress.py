# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Reading program leaderboard, streak, and achievement routes."""

from datetime import date, datetime, timedelta
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from ...core.database import get_db
from ...core.shortcuts import get_or_404
from ...core.rate_limit import limiter
from ...models.reading import (
    ReadingAchievement,
    ReadingLogEntry,
    ReadingProgram,
    ReadingRegistration,
)
from ...models.user import User
from ...schemas.reading import (
    LogEntryWithAchievementsResponse,
    ReadingAchievementResponse,
    ReadingLogEntryCreate,
    ReadingLogEntryResponse,
)
from .auth import get_current_user
from .dependencies import is_staff_or_admin
from pydantic import BaseModel
from .reading_program_helpers import _validate_log_entry_context

router = APIRouter()


# ============================================================================
# Leaderboard Endpoints (Upgrade 2)
# ============================================================================


class LeaderboardEntry(BaseModel):
    rank: int
    display_name: str
    total_books: int
    total_minutes: int
    total_pages: int
    achievement_count: int
    current_streak: int
    completion_percentage: float


class LeaderboardResponse(BaseModel):
    program_id: int
    program_name: str
    leaderboard_type: str
    entries: List[LeaderboardEntry]
    total_participants: int
    user_rank: Optional[int] = None


@router.get("/programs/{program_id}/leaderboard", response_model=LeaderboardResponse)
@limiter.limit("60/minute")
async def get_program_leaderboard(
    request: Request,
    program_id: int,
    sort_by: str = Query("minutes", description="Sort by: minutes, books, pages, achievements"),
    limit: int = Query(25, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user),
):
    """
    Get leaderboard for a reading program.
    Ranking, ordering, and pagination run at the SQL level so programs with
    thousands of participants stay fast and memory-bounded.
    """
    program = await get_or_404(db, ReadingProgram, program_id, "Program not found")

    valid_sort = ["minutes", "books", "pages", "achievements"]
    if sort_by not in valid_sort:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=f"sort_by must be one of: {valid_sort}"
        )

    stats_subq = (
        select(
            ReadingLogEntry.registration_id.label("reg_id"),
            func.coalesce(func.sum(ReadingLogEntry.minutes_read), 0).label("minutes"),
            func.coalesce(func.sum(ReadingLogEntry.books_read), 0).label("books"),
            func.coalesce(func.sum(ReadingLogEntry.pages_read), 0).label("pages"),
        )
        .group_by(ReadingLogEntry.registration_id)
        .subquery()
    )

    ach_subq = (
        select(
            ReadingAchievement.user_id.label("uid"),
            func.count(ReadingAchievement.id).label("ach_count"),
        )
        .where(ReadingAchievement.program_id == program_id)
        .group_by(ReadingAchievement.user_id)
        .subquery()
    )

    minutes_col = func.coalesce(stats_subq.c.minutes, 0)
    books_col = func.coalesce(stats_subq.c.books, 0)
    pages_col = func.coalesce(stats_subq.c.pages, 0)
    ach_col = func.coalesce(ach_subq.c.ach_count, 0)

    metric_col = {
        "minutes": minutes_col,
        "books": books_col,
        "pages": pages_col,
        "achievements": ach_col,
    }[sort_by]

    total_participants = (
        await db.execute(
            select(func.count(ReadingRegistration.id)).where(
                ReadingRegistration.program_id == program_id
            )
        )
    ).scalar() or 0

    if total_participants == 0:
        return LeaderboardResponse(
            program_id=program_id,
            program_name=program.name,
            leaderboard_type=sort_by,
            entries=[],
            total_participants=0,
            user_rank=None,
        )

    page_q = (
        select(
            ReadingRegistration.id.label("reg_id"),
            ReadingRegistration.user_id,
            ReadingRegistration.goal_target,
            User.first_name,
            minutes_col.label("minutes"),
            books_col.label("books"),
            pages_col.label("pages"),
            ach_col.label("ach_count"),
        )
        .join(User, User.id == ReadingRegistration.user_id)
        .outerjoin(stats_subq, stats_subq.c.reg_id == ReadingRegistration.id)
        .outerjoin(ach_subq, ach_subq.c.uid == ReadingRegistration.user_id)
        .where(ReadingRegistration.program_id == program_id)
        .order_by(metric_col.desc(), ReadingRegistration.id.asc())
        .limit(limit)
        .offset(offset)
    )
    page_rows = (await db.execute(page_q)).all()

    entries: List[LeaderboardEntry] = []
    for i, row in enumerate(page_rows, start=offset + 1):
        minutes_v = int(row.minutes or 0)
        books_v = int(row.books or 0)
        pages_v = int(row.pages or 0)
        ach_v = int(row.ach_count or 0)

        completion = 0.0
        if row.goal_target and row.goal_target > 0:
            if program.reading_goal_type == "minutes":
                completion = (minutes_v / row.goal_target) * 100
            elif program.reading_goal_type == "books":
                completion = (books_v / row.goal_target) * 100
            elif program.reading_goal_type == "pages":
                completion = (pages_v / row.goal_target) * 100

        display_name = f"Reader #{row.user_id % 10000:04d}"
        if row.first_name:
            display_name = f"{row.first_name[:1]}***"

        entries.append(
            LeaderboardEntry(
                rank=i,
                display_name=display_name,
                total_books=books_v,
                total_minutes=minutes_v,
                total_pages=pages_v,
                achievement_count=ach_v,
                current_streak=0,
                completion_percentage=min(round(completion, 2), 100.0),
            )
        )

    user_rank: Optional[int] = None
    if current_user:
        my_row = (
            await db.execute(
                select(metric_col.label("m"), ReadingRegistration.id.label("rid"))
                .select_from(ReadingRegistration)
                .outerjoin(stats_subq, stats_subq.c.reg_id == ReadingRegistration.id)
                .outerjoin(ach_subq, ach_subq.c.uid == ReadingRegistration.user_id)
                .where(
                    ReadingRegistration.program_id == program_id,
                    ReadingRegistration.user_id == current_user.id,
                )
            )
        ).first()
        if my_row is not None:
            my_metric = int(my_row.m or 0)
            my_rid = my_row.rid
            higher = (
                await db.execute(
                    select(func.count())
                    .select_from(ReadingRegistration)
                    .outerjoin(stats_subq, stats_subq.c.reg_id == ReadingRegistration.id)
                    .outerjoin(ach_subq, ach_subq.c.uid == ReadingRegistration.user_id)
                    .where(
                        ReadingRegistration.program_id == program_id,
                        or_(
                            metric_col > my_metric,
                            and_(metric_col == my_metric, ReadingRegistration.id < my_rid),
                        ),
                    )
                )
            ).scalar() or 0
            user_rank = int(higher) + 1

    return LeaderboardResponse(
        program_id=program_id,
        program_name=program.name,
        leaderboard_type=sort_by,
        entries=entries,
        total_participants=int(total_participants),
        user_rank=user_rank,
    )


# ============================================================================
# Streak Tracking Endpoints (Upgrade 3)
# ============================================================================


class StreakInfoResponse(BaseModel):
    current_streak: int
    longest_streak: int
    last_log_date: Optional[date] = None
    streak_at_risk: bool = False
    days_until_streak_lost: int = 1


@router.get("/registrations/{registration_id}/streak", response_model=StreakInfoResponse)
async def get_registration_streak(
    registration_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Get streak information for a reading registration.
    Tracks consecutive days of reading activity.
    """
    # Get registration
    registration = await get_or_404(
        db, ReadingRegistration, registration_id, "Registration not found"
    )

    # Check access
    is_staff = is_staff_or_admin(current_user)
    if not is_staff and registration.user_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Cannot view other users' streaks"
        )

    # Get all log entry dates
    entries_result = await db.execute(
        select(ReadingLogEntry.logged_at)
        .where(ReadingLogEntry.registration_id == registration_id)
        .order_by(ReadingLogEntry.logged_at.desc())
    )
    log_dates = [row[0].date() for row in entries_result.all()]

    if not log_dates:
        return StreakInfoResponse(
            current_streak=0,
            longest_streak=0,
            last_log_date=None,
            streak_at_risk=False,
            days_until_streak_lost=1,
        )

    # Get unique dates sorted
    unique_dates = sorted(set(log_dates), reverse=True)
    last_log = unique_dates[0]
    today = date.today()

    # Calculate current streak
    current_streak = 0
    days_gap = (today - last_log).days

    if days_gap <= 1:  # Logged today or yesterday
        current_streak = 1
        check_date = last_log
        for i in range(1, len(unique_dates)):
            expected = check_date - timedelta(days=1)
            if unique_dates[i] == expected:
                current_streak += 1
                check_date = unique_dates[i]
            else:
                break

    # Calculate longest streak (scan all dates)
    longest_streak = 0
    if unique_dates:
        streak = 1
        sorted_asc = sorted(unique_dates)
        for i in range(1, len(sorted_asc)):
            if (sorted_asc[i] - sorted_asc[i - 1]).days == 1:
                streak += 1
            else:
                longest_streak = max(longest_streak, streak)
                streak = 1
        longest_streak = max(longest_streak, streak)

    # Determine if streak is at risk
    streak_at_risk = days_gap == 1 and current_streak > 0
    days_until_lost = max(0, 2 - days_gap) if current_streak > 0 else 1

    return StreakInfoResponse(
        current_streak=current_streak,
        longest_streak=max(longest_streak, current_streak),
        last_log_date=last_log,
        streak_at_risk=streak_at_risk,
        days_until_streak_lost=days_until_lost,
    )


# ============================================================================
# Achievement Integration (connects to Upgrade 1)
# ============================================================================


class BadgeProgressResponse(BaseModel):
    badge_id: str
    name: str
    description: str
    type: str
    threshold: int
    current: int
    progress_percentage: float
    earned: bool
    earned_at: Optional[datetime] = None


@router.get("/registrations/{registration_id}/badges", response_model=List[BadgeProgressResponse])
async def get_badge_progress(
    registration_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Get progress towards all available badges for a registration.
    Shows both earned and in-progress badges.
    """
    from ...services.reading_achievement_service import ReadingAchievementService

    # Get registration
    registration = await get_or_404(
        db, ReadingRegistration, registration_id, "Registration not found"
    )

    # Check access
    is_staff = is_staff_or_admin(current_user)
    if not is_staff and registration.user_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Cannot view other users' badges"
        )

    # Use achievement service to get progress
    service = ReadingAchievementService(db)
    progress = await service.get_user_achievement_progress(
        registration.user_id, registration.program_id, registration_id
    )

    return [BadgeProgressResponse(**p) for p in progress]


@router.post(
    "/log-entries-with-achievements",
    response_model=LogEntryWithAchievementsResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_log_entry_with_achievements(
    entry: ReadingLogEntryCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Log reading activity and automatically check for new achievements.
    Returns the log entry and any newly earned badges.
    """
    from ...services.reading_achievement_service import ReadingAchievementService

    registration, _ = await _validate_log_entry_context(entry, db, current_user)

    # Create log entry
    db_entry = ReadingLogEntry(**entry.model_dump())
    db.add(db_entry)
    await db.commit()
    await db.refresh(db_entry)

    from ...services.reading_program_notifications_service import (
        try_send_progress_nudge_safe,
    )

    await try_send_progress_nudge_safe(db, db_entry.registration_id)

    # Check for new achievements
    service = ReadingAchievementService(db)
    new_achievements = await service.check_and_award_achievements(
        registration.user_id, registration.program_id, registration.id
    )

    return LogEntryWithAchievementsResponse(
        log_entry=ReadingLogEntryResponse.model_validate(db_entry),
        new_achievements=[ReadingAchievementResponse.model_validate(a) for a in new_achievements],
        achievements_earned=len(new_achievements),
    )
