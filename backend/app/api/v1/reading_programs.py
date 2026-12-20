# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""
Reading Programs API for L30 Library.
Manage reading challenges, summer reading, and reading log entries.
"""

from datetime import date, timedelta
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ...core.database import get_db
from ...core.shortcuts import get_or_404
from ...core.rate_limit import limiter
from ...models.reading import (
    ReadingLogEntry,
    ReadingPrize,
    ReadingProgram,
    ReadingProgramType,
    ReadingRegistration,
)
from ...models.user import User
from ...schemas.reading import (
    ReadingProgramCreate,
    ReadingProgramResponse,
)
from .auth import get_current_user
from .dependencies import check_staff_access
from pydantic import BaseModel, Field
from ...services.organization_features_service import OrganizationFeaturesService
from .reading_program_booklists import booklist_router
from .reading_program_paper_logs import paper_log_router
from .reading_program_registrations import router as registration_router
from .reading_program_log_entries import router as log_entry_router
from .reading_program_progress import router as progress_router
from .reading_program_convenience import router as convenience_router


async def require_reading_programs_enabled(db: AsyncSession = Depends(get_db)) -> None:
    enabled = await OrganizationFeaturesService.is_feature_enabled(db, "reading_programs_enabled")
    if not enabled:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Reading programs feature is not enabled",
        )


router = APIRouter(
    prefix="/reading-programs",
    tags=["reading-programs"],
    dependencies=[Depends(require_reading_programs_enabled)],
)


class PaginatedProgramsResponse(BaseModel):
    items: List[ReadingProgramResponse]
    total: int
    limit: int
    offset: int


class SummerLaunchRequest(BaseModel):
    name: str = Field(..., min_length=3, max_length=200)
    description: Optional[str] = None
    start_date: date
    end_date: date
    theme: str = Field(..., min_length=2, max_length=120)


class SummerLaunchTask(BaseModel):
    key: str
    title: str
    due_date: date
    notes: str
    status: str = "scheduled"


class SummerLaunchResponse(BaseModel):
    source_program_id: int
    new_program_id: int
    cloned_prizes: int
    theme: str
    tasks: List[SummerLaunchTask]


# ============================================================================
# Reading Programs CRUD
# ============================================================================


@router.get("", response_model=PaginatedProgramsResponse)
@limiter.limit("60/minute")
async def list_reading_programs_root(
    request: Request,
    active_only: bool = Query(False, description="Show only active programs"),
    program_type: Optional[ReadingProgramType] = Query(None, description="Filter by program type"),
    limit: int = Query(50, ge=1, le=100, description="Maximum number of programs to return"),
    offset: int = Query(0, ge=0, description="Number of programs to skip"),
    db: AsyncSession = Depends(get_db),
):
    """List all reading programs with pagination. Root endpoint."""
    # Build filter conditions
    conditions = []
    if active_only:
        conditions.append(ReadingProgram.is_active == True)
    if program_type:
        conditions.append(ReadingProgram.program_type == program_type)

    # Get total count
    count_query = select(func.count(ReadingProgram.id))
    if conditions:
        count_query = count_query.where(*conditions)
    total_result = await db.execute(count_query)
    total = total_result.scalar() or 0

    # Get paginated programs
    query = select(ReadingProgram)
    if conditions:
        query = query.where(*conditions)
    query = query.order_by(ReadingProgram.created_at.desc()).offset(offset).limit(limit)

    result = await db.execute(query)
    programs = result.scalars().all()

    if not programs:
        return PaginatedProgramsResponse(items=[], total=total, limit=limit, offset=offset)

    # Get program IDs for batch stats queries
    program_ids = [p.id for p in programs]

    # Batch query for registration counts (eliminates N+1)
    reg_counts_result = await db.execute(
        select(
            ReadingRegistration.program_id,
            func.count(ReadingRegistration.id).label("count"),
        )
        .where(ReadingRegistration.program_id.in_(program_ids))
        .group_by(ReadingRegistration.program_id)
    )
    reg_counts = {row[0]: row[1] for row in reg_counts_result.all()}

    # Batch query for reading stats (eliminates N+1)
    stats_result = await db.execute(
        select(
            ReadingRegistration.program_id,
            func.sum(ReadingLogEntry.minutes_read).label("total_minutes"),
            func.sum(ReadingLogEntry.books_read).label("total_books"),
        )
        .select_from(ReadingLogEntry)
        .join(ReadingRegistration)
        .where(ReadingRegistration.program_id.in_(program_ids))
        .group_by(ReadingRegistration.program_id)
    )
    reading_stats = {row[0]: (row[1], row[2]) for row in stats_result.all()}

    # Build responses using batched data
    responses = []
    for program in programs:
        response = ReadingProgramResponse.model_validate(program)
        response.registration_count = reg_counts.get(program.id, 0)
        stats = reading_stats.get(program.id, (0, 0))
        response.total_minutes_read = int(stats[0]) if stats[0] else 0
        response.total_books_read = int(stats[1]) if stats[1] else 0
        responses.append(response)

    return PaginatedProgramsResponse(
        items=responses,
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post(
    "/programs", response_model=ReadingProgramResponse, status_code=status.HTTP_201_CREATED
)
async def create_reading_program(
    program: ReadingProgramCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Create a new reading program (staff only)."""
    check_staff_access(current_user)

    # Validate dates
    if program.end_date <= program.start_date:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="End date must be after start date"
        )

    db_program = ReadingProgram(**program.model_dump(), created_by_id=current_user.id)

    db.add(db_program)
    await db.commit()
    await db.refresh(db_program)

    # Calculate stats
    registration_count_result = await db.execute(
        select(func.count(ReadingRegistration.id)).where(
            ReadingRegistration.program_id == db_program.id
        )
    )
    registration_count = registration_count_result.scalar() or 0

    response = ReadingProgramResponse.model_validate(db_program)
    response.registration_count = registration_count
    response.total_minutes_read = 0
    response.total_books_read = 0

    return response


@router.post("/programs/{program_id}/launch-summer", response_model=SummerLaunchResponse)
async def launch_summer_reading_automation(
    program_id: int,
    payload: SummerLaunchRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Clone a prior program and generate an automated summer launch plan."""
    check_staff_access(current_user)

    if payload.end_date <= payload.start_date:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="End date must be after start date"
        )

    source_program = await get_or_404(db, ReadingProgram, program_id, "Source program not found")

    cloned_program = ReadingProgram(
        name=payload.name,
        description=payload.description or source_program.description,
        program_type=ReadingProgramType.summer,
        age_group=source_program.age_group,
        target_age_min=source_program.target_age_min,
        target_age_max=source_program.target_age_max,
        start_date=payload.start_date,
        end_date=payload.end_date,
        reading_goal_type=source_program.reading_goal_type,
        reading_goal_value=source_program.reading_goal_value,
        is_active=True,
        is_school_program=source_program.is_school_program,
        partner_id=source_program.partner_id,
        curriculum_alignment=source_program.curriculum_alignment,
        grade_levels=source_program.grade_levels,
        reading_levels=source_program.reading_levels,
        created_by_id=current_user.id,
    )
    db.add(cloned_program)
    await db.flush()

    source_prizes_result = await db.execute(
        select(ReadingPrize).where(ReadingPrize.program_id == source_program.id)
    )
    source_prizes = source_prizes_result.scalars().all()

    cloned_prizes = 0
    for prize in source_prizes:
        db.add(
            ReadingPrize(
                program_id=cloned_program.id,
                name=prize.name,
                description=prize.description,
                prize_type=prize.prize_type,
                prize_value=prize.prize_value,
                image_url=prize.image_url,
                threshold_type=prize.threshold_type,
                threshold_value=prize.threshold_value,
                quantity_available=prize.quantity_available,
                quantity_redeemed=0,
                is_active=True,
                available_from=payload.start_date,
                available_until=payload.end_date,
                sort_order=prize.sort_order,
                notes=prize.notes,
                created_by_id=current_user.id,
            )
        )
        cloned_prizes += 1

    await db.commit()

    kickoff_date = payload.start_date + timedelta(days=2)
    celebration_date = payload.end_date + timedelta(days=3)
    registration_live_date = payload.start_date - timedelta(days=21)

    tasks = [
        SummerLaunchTask(
            key="clone_structure",
            title="Clone last year's program structure",
            due_date=payload.start_date - timedelta(days=30),
            notes="Program and settings cloned from prior year baseline.",
        ),
        SummerLaunchTask(
            key="update_dates_theme",
            title="Update dates and themes",
            due_date=payload.start_date - timedelta(days=29),
            notes=f"Theme set to '{payload.theme}' and schedule refreshed.",
        ),
        SummerLaunchTask(
            key="prize_inventory",
            title="Prize inventory setup",
            due_date=payload.start_date - timedelta(days=24),
            notes=f"{cloned_prizes} prior prize templates cloned and reset for new inventory counts.",
        ),
        SummerLaunchTask(
            key="reading_log_config",
            title="Reading log configuration",
            due_date=payload.start_date - timedelta(days=21),
            notes="Goal type and thresholds copied; logging windows aligned to program dates.",
        ),
        SummerLaunchTask(
            key="marketing_materials",
            title="Marketing material generation",
            due_date=payload.start_date - timedelta(days=18),
            notes=f"Auto-brief generated for '{payload.theme}' social, flyer, and newsletter assets.",
        ),
        SummerLaunchTask(
            key="registration_activation",
            title="Registration page activation",
            due_date=registration_live_date,
            notes=f"Registration opens {registration_live_date.isoformat()} for patrons.",
        ),
        SummerLaunchTask(
            key="staff_training",
            title="Staff training checklist",
            due_date=payload.start_date - timedelta(days=14),
            notes="Checklist includes scripts, FAQs, and escalation pathways.",
        ),
        SummerLaunchTask(
            key="kickoff_scheduling",
            title="Kickoff event scheduling",
            due_date=kickoff_date,
            notes=f"Kickoff event queued for {kickoff_date.isoformat()}.",
        ),
        SummerLaunchTask(
            key="partner_reminders",
            title="Partner coordination reminders",
            due_date=payload.start_date - timedelta(days=10),
            notes="Reminder cadence created for schools and community partners.",
        ),
        SummerLaunchTask(
            key="dashboard_tracking",
            title="Progress tracking dashboards",
            due_date=payload.start_date - timedelta(days=7),
            notes="Dashboard tiles prepared for registration, logs, and prize redemptions.",
        ),
        SummerLaunchTask(
            key="celebration_planning",
            title="Celebration event planning",
            due_date=celebration_date,
            notes=f"Celebration planning milestone set for {celebration_date.isoformat()}.",
        ),
    ]

    return SummerLaunchResponse(
        source_program_id=source_program.id,
        new_program_id=cloned_program.id,
        cloned_prizes=cloned_prizes,
        theme=payload.theme,
        tasks=tasks,
    )


@router.get("/programs", response_model=PaginatedProgramsResponse)
@limiter.limit("60/minute")
async def list_reading_programs(
    request: Request,
    active_only: bool = Query(False, description="Show only active programs"),
    program_type: Optional[ReadingProgramType] = Query(None, description="Filter by program type"),
    limit: int = Query(50, ge=1, le=100, description="Maximum number of programs to return"),
    offset: int = Query(0, ge=0, description="Number of programs to skip"),
    db: AsyncSession = Depends(get_db),
):
    """List all reading programs with pagination (public endpoint)."""

    # Build filter conditions
    conditions = []
    if active_only:
        conditions.append(ReadingProgram.is_active == True)
    if program_type:
        conditions.append(ReadingProgram.program_type == program_type)

    # Get total count
    count_query = select(func.count(ReadingProgram.id))
    if conditions:
        count_query = count_query.where(*conditions)
    total_result = await db.execute(count_query)
    total = total_result.scalar() or 0

    # Get paginated programs
    query = select(ReadingProgram)
    if conditions:
        query = query.where(*conditions)
    query = query.order_by(ReadingProgram.start_date.desc()).offset(offset).limit(limit)

    result = await db.execute(query)
    programs = result.scalars().all()

    if not programs:
        return PaginatedProgramsResponse(items=[], total=total, limit=limit, offset=offset)

    # Get program IDs for batch stats queries
    program_ids = [p.id for p in programs]

    # Batch query for registration counts (eliminates N+1)
    reg_counts_result = await db.execute(
        select(
            ReadingRegistration.program_id,
            func.count(ReadingRegistration.id).label("count"),
        )
        .where(ReadingRegistration.program_id.in_(program_ids))
        .group_by(ReadingRegistration.program_id)
    )
    reg_counts = {row[0]: row[1] for row in reg_counts_result.all()}

    # Batch query for reading stats (eliminates N+1)
    stats_result = await db.execute(
        select(
            ReadingRegistration.program_id,
            func.sum(ReadingLogEntry.minutes_read).label("total_minutes"),
            func.sum(ReadingLogEntry.books_read).label("total_books"),
        )
        .select_from(ReadingLogEntry)
        .join(ReadingRegistration)
        .where(ReadingRegistration.program_id.in_(program_ids))
        .group_by(ReadingRegistration.program_id)
    )
    reading_stats = {row[0]: (row[1], row[2]) for row in stats_result.all()}

    # Build responses using batched data
    responses = []
    for program in programs:
        response = ReadingProgramResponse.model_validate(program)
        response.registration_count = reg_counts.get(program.id, 0)
        stats = reading_stats.get(program.id, (0, 0))
        response.total_minutes_read = int(stats[0]) if stats[0] else 0
        response.total_books_read = int(stats[1]) if stats[1] else 0
        responses.append(response)

    return PaginatedProgramsResponse(
        items=responses,
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/programs/{program_id}", response_model=ReadingProgramResponse)
@limiter.limit("120/minute")
async def get_reading_program(
    request: Request,
    program_id: int,
    db: AsyncSession = Depends(get_db),
):
    """Get a specific reading program (public endpoint)."""

    program = await get_or_404(db, ReadingProgram, program_id, "Program not found")

    # Get stats
    reg_result = await db.execute(
        select(func.count(ReadingRegistration.id)).where(
            ReadingRegistration.program_id == program.id
        )
    )
    registration_count = reg_result.scalar() or 0

    stats_result = await db.execute(
        select(func.sum(ReadingLogEntry.minutes_read), func.sum(ReadingLogEntry.books_read))
        .select_from(ReadingLogEntry)
        .join(ReadingRegistration)
        .where(ReadingRegistration.program_id == program.id)
    )
    stats = stats_result.first()
    total_minutes = int(stats[0]) if stats and stats[0] else 0
    total_books = int(stats[1]) if stats and stats[1] else 0

    response = ReadingProgramResponse.model_validate(program)
    response.registration_count = registration_count
    response.total_minutes_read = total_minutes
    response.total_books_read = total_books

    return response


@router.put("/programs/{program_id}", response_model=ReadingProgramResponse)
async def update_reading_program(
    program_id: int,
    program_update: ReadingProgramCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Update a reading program (staff only)."""
    check_staff_access(current_user)

    program = await get_or_404(db, ReadingProgram, program_id, "Program not found")

    # Validate dates
    if program_update.end_date <= program_update.start_date:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="End date must be after start date"
        )

    # Update fields
    for field, value in program_update.model_dump().items():
        setattr(program, field, value)

    await db.commit()
    await db.refresh(program)

    # Get stats
    reg_result = await db.execute(
        select(func.count(ReadingRegistration.id)).where(
            ReadingRegistration.program_id == program.id
        )
    )
    registration_count = reg_result.scalar() or 0

    stats_result = await db.execute(
        select(func.sum(ReadingLogEntry.minutes_read), func.sum(ReadingLogEntry.books_read))
        .select_from(ReadingLogEntry)
        .join(ReadingRegistration)
        .where(ReadingRegistration.program_id == program.id)
    )
    stats = stats_result.first()
    total_minutes = int(stats[0]) if stats and stats[0] else 0
    total_books = int(stats[1]) if stats and stats[1] else 0

    response = ReadingProgramResponse.model_validate(program)
    response.registration_count = registration_count
    response.total_minutes_read = total_minutes
    response.total_books_read = total_books

    return response


@router.delete("/programs/{program_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_reading_program(
    program_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Delete a reading program (staff only)."""
    check_staff_access(current_user)

    program = await get_or_404(db, ReadingProgram, program_id, "Program not found")

    # Check if program has registrations
    reg_count_result = await db.execute(
        select(func.count(ReadingRegistration.id)).where(
            ReadingRegistration.program_id == program_id
        )
    )
    reg_count = reg_count_result.scalar() or 0

    if reg_count > 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cannot delete program with {reg_count} active registration(s). Mark as inactive instead.",
        )

    await db.delete(program)
    await db.commit()

    return None


# Keep extracted route groups at the end to preserve FastAPI match order.
router.include_router(registration_router)
router.include_router(log_entry_router)
router.include_router(progress_router)
router.include_router(convenience_router)
router.include_router(booklist_router)
router.include_router(paper_log_router)
