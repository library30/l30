# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""
Learning - Course & Enrollment API Endpoints

Provides endpoints for:
- Course listing and details
- Course CRUD (staff/admin)
- User enrollment
"""

from app.core.logging import get_logger
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from ...core.database import get_db
from ...core.shortcuts import get_or_404
from ...models.learning import Course, CourseLifecycleStage, CourseSkill, Lesson, Module, Skill
from ...models.user import User, UserRole
from ...schemas.learning import (
    CourseBrief,
    CourseCreate,
    CourseListItem,
    CourseResponse,
    CourseUpdate,
    CourseWithModules,
    CoursePrerequisitesStatus,
)
from .auth import get_current_user_optional
from .dependencies import can_access_course, is_admin, is_staff_or_admin, require_staff
from .learning_team import (
    assign_course_to_report as assign_course_to_report,
    get_team_progress_endpoint as get_team_progress_endpoint,
    router as learning_team_router,
)
from .learning_helpers import (
    check_circular_prerequisites,
    _skills_for_course,
    get_prerequisite_courses_with_status,
    _coerce_lifecycle_stage,
)
from .learning_admin_routes import router as learning_admin_router
from .learning_clone_import_routes import router as learning_clone_import_router
from .learning_content_routes import router as learning_content_router
from .learning_enrollment_routes import router as learning_enrollment_router
from ...services.course_lifecycle_service import transition_course_stage

logger = get_logger(__name__)

router = APIRouter(prefix="/learning", tags=["learning"])
router.include_router(learning_admin_router)
router.include_router(learning_clone_import_router)
router.include_router(learning_content_router)
router.include_router(learning_enrollment_router)


# ============ COURSES ============


@router.get("/courses", response_model=List[CourseListItem])
async def list_courses(
    response: Response,
    db: AsyncSession = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user_optional),
    difficulty: Optional[str] = Query(
        None,
        pattern=r"^(beginner|intermediate|advanced)$",
        description="Filter by course difficulty",
    ),
    duration_min: Optional[int] = Query(
        None, ge=0, description="Minimum estimated_minutes (inclusive)"
    ),
    duration_max: Optional[int] = Query(
        None, ge=0, description="Maximum estimated_minutes (inclusive)"
    ),
    content_type: Optional[str] = Query(
        None,
        pattern=r"^(article|video|quiz|mixed)$",
        description="Filter by lesson content type. article/video/quiz match courses with at least one lesson of that type; mixed matches courses with 2+ distinct lesson_type values.",
    ),
    search: Optional[str] = Query(
        None, max_length=100, description="Case-insensitive substring match on title or description"
    ),
    limit: int = Query(50, ge=1, le=200, description="Max rows to return (default 50, max 200)"),
    offset: int = Query(0, ge=0, description="Pagination offset"),
):
    """List published courses. Public endpoint - anonymous users see patron-level courses.

    Filters (all optional, composed with AND):
      - difficulty: beginner | intermediate | advanced
      - duration_min / duration_max: clamp on courses.estimated_minutes (NULL excluded when either bound is set)
      - content_type: article|video|quiz (course has >=1 lesson of that type) or mixed (>=2 distinct lesson_types)
      - search: ILIKE substring match on title OR description
      - limit (default 50, max 200) + offset

    Response body shape is unchanged (List[CourseListItem]). The unfiltered-by-limit
    total row count is returned in the X-Total-Count header.
    """
    # Subquery for module counts per course
    module_counts = (
        select(Module.course_id, func.count(Module.id).label("module_count"))
        .group_by(Module.course_id)
        .subquery()
    )

    # Subquery for lesson counts per course
    lesson_counts = (
        select(Module.course_id, func.count(Lesson.id).label("lesson_count"))
        .join(Lesson, Lesson.module_id == Module.id)
        .group_by(Module.course_id)
        .subquery()
    )

    # Base predicate list — shared by the row query and the total-count query so
    # X-Total-Count stays consistent with the filtered (but un-paginated) result set.
    base_where = [
        Course.lifecycle_stage == CourseLifecycleStage.PUBLISHED,
        Course.deleted_at.is_(None),
    ]

    # Access level filter (same role gating as before):
    # - Anonymous / Patron: patron-level only
    # - Staff: patron + staff
    # - Admin / Director / Super Admin: all access levels (no filter)
    if current_user is None or current_user.role == UserRole.PATRON:
        base_where.append(Course.access_level == "patron")
    elif current_user.role == UserRole.STAFF:
        base_where.append(Course.access_level.in_(["patron", "staff"]))
    elif not is_admin(current_user):
        # Safety net: unknown or future roles default to patron-level access
        base_where.append(Course.access_level == "patron")

    if difficulty is not None:
        base_where.append(Course.difficulty == difficulty)

    if duration_min is not None:
        base_where.append(Course.estimated_minutes >= duration_min)
    if duration_max is not None:
        base_where.append(Course.estimated_minutes <= duration_max)

    if search:
        like = f"%{search}%"
        base_where.append((Course.title.ilike(like)) | (Course.description.ilike(like)))

    if content_type is not None:
        # Course has no content_type column — derive from the lesson_type values
        # of lessons belonging to this course's modules. "article"/"video"/"quiz"
        # = any lesson with that lesson_type. "mixed" = at least 2 distinct
        # lesson_type values across the course's lessons.
        if content_type == "mixed":
            mixed_subq = (
                select(Module.course_id)
                .join(Lesson, Lesson.module_id == Module.id)
                .group_by(Module.course_id)
                .having(func.count(func.distinct(Lesson.lesson_type)) >= 2)
                .subquery()
            )
            base_where.append(Course.id.in_(select(mixed_subq.c.course_id)))
        else:
            ct_subq = (
                select(Module.course_id)
                .join(Lesson, Lesson.module_id == Module.id)
                .where(Lesson.lesson_type == content_type)
                .subquery()
            )
            base_where.append(Course.id.in_(select(ct_subq.c.course_id)))

    # Wave 5: eager-load course_skills + their Skill so the SkillBrief
    # mapping is a single round-trip instead of N+1 per row.
    query = (
        select(
            Course,
            func.coalesce(module_counts.c.module_count, 0).label("module_count"),
            func.coalesce(lesson_counts.c.lesson_count, 0).label("lesson_count"),
        )
        .options(selectinload(Course.course_skills).joinedload(CourseSkill.skill))
        .outerjoin(module_counts, Course.id == module_counts.c.course_id)
        .outerjoin(lesson_counts, Course.id == lesson_counts.c.course_id)
    )
    for predicate in base_where:
        query = query.where(predicate)

    # Total-count query: same filters, no limit/offset, no joins/eager loads.
    count_query = select(func.count()).select_from(Course)
    for predicate in base_where:
        count_query = count_query.where(predicate)
    total = (await db.execute(count_query)).scalar_one()
    response.headers["X-Total-Count"] = str(total)

    result = await db.execute(query.order_by(Course.created_at.desc()).limit(limit).offset(offset))
    rows = result.all()

    course_list = []
    for row in rows:
        course = row[0]
        module_count = row[1]
        lesson_count = row[2]

        course_data = CourseListItem(
            **{c.name: getattr(course, c.name) for c in course.__table__.columns},
            module_count=module_count,
            lesson_count=lesson_count,
            skills=_skills_for_course(course),
        )
        course_list.append(course_data)

    return course_list


@router.get("/courses/{course_id}", response_model=CourseWithModules)
async def get_course(
    course_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user_optional),
):
    """Get course details with modules and lessons."""
    result = await db.execute(
        select(Course)
        .options(
            selectinload(Course.modules).selectinload(Module.lessons).selectinload(Lesson.variants),
            # Wave 5: eager-load skills for the chip strip on detail page too.
            selectinload(Course.course_skills).joinedload(CourseSkill.skill),
        )
        .where(Course.id == course_id)
        .where(Course.deleted_at.is_(None))
    )
    course = result.scalar_one_or_none()

    if not course:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Course not found")

    # Non-published courses are only visible to staff/admin
    if course.lifecycle_stage != CourseLifecycleStage.PUBLISHED and not (
        current_user and is_staff_or_admin(current_user)
    ):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Course not found")

    # Check access level: anonymous users can only see patron courses,
    # authenticated users are checked via can_access_course
    if not current_user:
        if course.access_level != "patron":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN, detail="You don't have access to this course"
            )
    elif not can_access_course(current_user, course):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="You don't have access to this course"
        )

    return course


@router.get("/courses/{course_id}/prerequisites", response_model=CoursePrerequisitesStatus)
async def get_course_prerequisites(
    course_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user_optional),
):
    """
    Get the prerequisite courses for a course and their completion status.

    Returns a list of prerequisites with:
    - id: Course ID
    - title: Course title
    - completed: Whether the current user has completed the course (false if not logged in)

    Also returns:
    - all_met: True if all prerequisites are completed
    - missing_count: Number of incomplete prerequisites
    """
    course = await get_or_404(db, Course, course_id, "Course not found")

    # Check if course is published or user is staff/admin
    if course.lifecycle_stage != CourseLifecycleStage.PUBLISHED and not (
        current_user and is_staff_or_admin(current_user)
    ):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Course not found")

    # Check access permissions
    if current_user and not can_access_course(current_user, course):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="You don't have access to this course"
        )
    if not current_user and course.access_level != "patron":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="You don't have access to this course"
        )

    prerequisite_ids = course.prerequisite_course_ids or []

    if not prerequisite_ids:
        return CoursePrerequisitesStatus(prerequisites=[], all_met=True, missing_count=0)

    # Get prerequisites with completion status
    user_id = current_user.id if current_user else None
    prerequisites = await get_prerequisite_courses_with_status(db, prerequisite_ids, user_id)

    incomplete_count = sum(1 for p in prerequisites if not p.completed)

    return CoursePrerequisitesStatus(
        prerequisites=prerequisites, all_met=incomplete_count == 0, missing_count=incomplete_count
    )


@router.post("/courses", response_model=CourseResponse, status_code=status.HTTP_201_CREATED)
async def create_course(
    course_in: CourseCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Create a new course (staff/admin only)."""
    # Validate prerequisite course IDs exist if provided
    prereq_ids = course_in.prerequisite_course_ids or []
    if prereq_ids:
        prereq_result = await db.execute(select(Course.id).where(Course.id.in_(prereq_ids)))
        existing_prereq_ids = {row[0] for row in prereq_result.all()}
        missing_ids = set(prereq_ids) - existing_prereq_ids

        if missing_ids:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"The following prerequisite course IDs do not exist: {sorted(missing_ids)}",
            )

    # Wave 1 (course-authoring friction strip): stamp the creator so sweep
    # emails (W1-B) know whom to notify and the import endpoint (W1-D) can
    # carry creator attribution forward. Historical rows pre-dating this
    # column stay NULL — no backfill is possible.
    course = Course(
        **course_in.model_dump(),
        created_by_id=current_user.id,
    )
    db.add(course)
    await db.commit()
    await db.refresh(course)
    return course


@router.put("/courses/{course_id}", response_model=CourseResponse)
async def update_course(
    course_id: int,
    course_update: CourseUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Update a course (staff/admin only)."""
    course = await get_or_404(db, Course, course_id, "Course not found")

    update_data = course_update.model_dump(exclude_unset=True)

    # Validate prerequisite_course_ids if provided
    if "prerequisite_course_ids" in update_data:
        new_prereqs = update_data["prerequisite_course_ids"] or []

        if new_prereqs:
            # Check that all prerequisite courses exist
            prereq_result = await db.execute(select(Course.id).where(Course.id.in_(new_prereqs)))
            existing_prereq_ids = {row[0] for row in prereq_result.all()}
            missing_ids = set(new_prereqs) - existing_prereq_ids

            if missing_ids:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"The following prerequisite course IDs do not exist: {sorted(missing_ids)}",
                )

            # Check for circular dependencies
            if await check_circular_prerequisites(db, course_id, new_prereqs):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Cannot set these prerequisites: this would create a circular dependency. "
                    "A course cannot require itself or require a course that eventually requires it.",
                )

    for field, value in update_data.items():
        setattr(course, field, value)

    await db.commit()
    await db.refresh(course)
    return course


@router.delete("/courses/{course_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_course(
    course_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Delete a course (staff/admin only).

    Implemented as a cascade-archive through the existing 3-state lifecycle
    (draft/published/archived) rather than a destructive delete: nothing is
    dropped from the database, and the course is recoverable via the same
    archived -> draft "Restore" transition the Course Admin UI already
    exposes (POST /admin/courses/{id}/transition).

    Modules and lessons have no lifecycle/visibility state of their own —
    every endpoint that serves them (the nested CourseWithModules payload,
    GET .../modules, enrollment) already gates purely on the parent
    course's ``lifecycle_stage``. Archiving the course therefore cascades
    their invisibility to patrons for free, with no schema change and no
    risk of orphaning them: they stay attached to the (now archived)
    course and come back automatically if the course is restored.

    404 if the course doesn't exist, is legacy soft-deleted
    (``deleted_at`` set), or is already archived (idempotent — matches the
    old soft-delete contract where deleting twice 404s the second time).
    """
    course = await get_or_404(db, Course, course_id, "Course not found")

    if course.deleted_at is not None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Course not found")

    _coerce_lifecycle_stage(course)

    if course.lifecycle_stage == CourseLifecycleStage.ARCHIVED:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Course not found")

    try:
        await transition_course_stage(
            db,
            course,
            CourseLifecycleStage.ARCHIVED,
            actor=current_user,
            note="Archived via course deletion",
        )
    except ValueError as exc:
        # Defensive: the ARCHIVED check above should already have caught
        # this (every stage but ARCHIVED itself allows -> ARCHIVED).
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    await db.commit()
    return {"message": "Course archived"}


@router.post("/courses/{course_id}/restore", response_model=dict)
async def restore_course(
    course_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Restore a soft-deleted course (staff/admin only)."""
    result = await db.execute(select(Course).where(Course.id == course_id))
    course = result.scalar_one_or_none()
    if not course or course.deleted_at is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="No deleted course found with that ID"
        )

    course.deleted_at = None
    course.deleted_by_id = None
    await db.commit()
    return {"id": course.id, "title": course.title, "message": "Course restored"}


# ============ SKILL → COURSES (Wave 5) ============


# ============ SKILL → COURSES (Wave 5) ============


@router.get("/skills/{skill_id}/courses", response_model=List[CourseBrief])
async def list_courses_for_skill(
    skill_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """List the courses that build a given skill (Wave 5).

    Powers the "Show N courses that build this skill" disclosure on the
    Skills tab. Staff-only (`require_staff`) — this view is part of the
    staff training admin surface; patrons consume the public course list
    instead.

    Returns a list of `CourseBrief` ordered by course title for predictable
    rendering. 404 if the skill doesn't exist (so the frontend can show a
    clean error rather than an empty disclosure that's actually wrong).
    """
    # Confirm the skill exists — distinguishes "no courses tagged yet"
    # (200 + []) from "no such skill" (404).
    skill = await db.get(Skill, skill_id)
    if skill is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Skill not found")

    # Single round-trip: pull the association rows + their joined Course in
    # one query. Filter out soft-deleted and unpublished courses so the
    # public-facing chip → reverse view stays consistent with what users
    # can actually open.
    result = await db.execute(
        select(CourseSkill)
        .options(selectinload(CourseSkill.course))
        .where(CourseSkill.skill_id == skill_id)
    )
    rows = result.scalars().all()

    briefs: List[CourseBrief] = []
    for cs in rows:
        course = cs.course
        if course is None or course.deleted_at is not None:
            continue
        if course.lifecycle_stage != CourseLifecycleStage.PUBLISHED:
            continue
        briefs.append(CourseBrief(id=course.id, title=course.title, level_taught=cs.level_taught))

    # Stable, plain-language ordering for the disclosure list.
    briefs.sort(key=lambda b: b.title.lower())
    return briefs


router.include_router(learning_team_router)
