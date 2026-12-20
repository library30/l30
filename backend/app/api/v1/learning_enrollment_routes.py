# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Enrollment and progress routes."""

from typing import List

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from ...core.database import get_db
from ...models.learning import (
    Course,
    CourseLifecycleStage,
    CourseSkill,
    Enrollment,
    Lesson,
    LessonProgress,
    Module,
)
from ...models.gamification import UserStats
from ...models.user import User
from ...schemas.learning import EnrolledCourse, EnrollmentResponse, CourseProgressResponse
from .auth import get_current_user
from .dependencies import can_access_course
from datetime import datetime, timedelta, timezone
from .learning_helpers import get_prerequisite_courses_with_status

router = APIRouter()


# ============ ENROLLMENTS ============


@router.post(
    "/courses/{course_id}/enroll",
    response_model=EnrollmentResponse,
    status_code=status.HTTP_201_CREATED,
)
async def enroll_in_course(
    course_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Enroll current user in a course."""
    result = await db.execute(select(Course).where(Course.id == course_id))
    course = result.scalar_one_or_none()

    if not course or course.lifecycle_stage != CourseLifecycleStage.PUBLISHED:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Course not found")

    if not can_access_course(current_user, course):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="You don't have access to this course"
        )

    # Check prerequisite courses are completed
    prerequisite_ids = course.prerequisite_course_ids or []
    if prerequisite_ids:
        prerequisites = await get_prerequisite_courses_with_status(
            db, prerequisite_ids, current_user.id
        )
        incomplete_prereqs = [p for p in prerequisites if not p.completed]

        if incomplete_prereqs:
            missing_titles = [p.title for p in incomplete_prereqs]
            missing_count = len(incomplete_prereqs)

            # Build a helpful, accessible error message
            if missing_count == 1:
                detail = (
                    f"You must complete the prerequisite course before enrolling: "
                    f'"{missing_titles[0]}". '
                    f"Please complete this course first and then try again."
                )
            else:
                titles_list = ", ".join(f'"{t}"' for t in missing_titles[:-1])
                titles_list += f', and "{missing_titles[-1]}"'
                detail = (
                    f"You must complete {missing_count} prerequisite courses before enrolling: "
                    f"{titles_list}. "
                    f"Please complete these courses first and then try again."
                )

            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=detail)

    existing = await db.execute(
        select(Enrollment).where(
            Enrollment.user_id == current_user.id, Enrollment.course_id == course_id
        )
    )
    if existing.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Already enrolled in this course"
        )

    # Compute due_at from the course's configured duration. NULL = no deadline.
    now = datetime.now(timezone.utc)
    due_at = now + timedelta(days=course.duration_days) if course.duration_days else None
    enrollment = Enrollment(
        user_id=current_user.id,
        course_id=course_id,
        enrolled_at=now,
        due_at=due_at,
    )
    db.add(enrollment)

    # Auto-create UserStats on first enrollment so the gamification surface
    # (XP, streaks, level) has a row to read instead of 404'ing for users
    # who enrolled before ever loading the stats page. Mirrors the lazy
    # create in learning_gamification.get_my_stats.
    stats_result = await db.execute(select(UserStats).where(UserStats.user_id == current_user.id))
    if stats_result.scalar_one_or_none() is None:
        db.add(
            UserStats(
                user_id=current_user.id,
                total_xp=0,
                current_streak=0,
                longest_streak=0,
                lessons_completed=0,
                courses_completed=0,
                labs_completed=0,
            )
        )

    try:
        await db.commit()
    except Exception:
        await db.rollback()
        raise
    await db.refresh(enrollment)
    return enrollment


@router.get("/my-courses", response_model=List[EnrolledCourse])
async def list_my_courses(
    db: AsyncSession = Depends(get_db), current_user: User = Depends(get_current_user)
):
    """List courses the current user is enrolled in with progress."""
    # Get enrollments with courses.
    # Wave 5: eager-load course_skills + their Skill so the inline chip strip
    # on the trainings table doesn't trigger N+1 round-trips per row. The
    # `Course.skills` @property reads `course_skills` from `__dict__`, so
    # the relationship MUST be loaded here.
    result = await db.execute(
        select(Enrollment)
        .options(
            selectinload(Enrollment.course)
            .selectinload(Course.course_skills)
            .joinedload(CourseSkill.skill)
        )
        .where(Enrollment.user_id == current_user.id)
        .order_by(Enrollment.enrolled_at.desc())
    )
    enrollments = result.scalars().all()

    if not enrollments:
        return []

    # Get course IDs for batch queries
    course_ids = [e.course_id for e in enrollments]

    # Batch query: total lessons per course
    lesson_counts_result = await db.execute(
        select(Module.course_id, func.count(Lesson.id).label("total"))
        .join(Lesson, Lesson.module_id == Module.id)
        .where(Module.course_id.in_(course_ids))
        .group_by(Module.course_id)
    )
    lesson_counts = {row[0]: row[1] for row in lesson_counts_result.all()}

    # Batch query: completed lessons per course for this user
    completed_counts_result = await db.execute(
        select(Module.course_id, func.count(LessonProgress.id).label("completed"))
        .join(Lesson, Lesson.module_id == Module.id)
        .join(LessonProgress, LessonProgress.lesson_id == Lesson.id)
        .where(
            Module.course_id.in_(course_ids),
            LessonProgress.user_id == current_user.id,
            LessonProgress.status == "completed",
        )
        .group_by(Module.course_id)
    )
    completed_counts = {row[0]: row[1] for row in completed_counts_result.all()}

    # Build response
    enrolled_courses = []
    for enrollment in enrollments:
        total_lessons = lesson_counts.get(enrollment.course_id, 0)
        completed_lessons = completed_counts.get(enrollment.course_id, 0)
        progress = (completed_lessons / total_lessons * 100) if total_lessons > 0 else 0

        enrolled_courses.append(
            EnrolledCourse(
                course=enrollment.course,
                enrollment=enrollment,
                progress_percentage=round(progress, 1),
                completed_lessons=completed_lessons,
                total_lessons=total_lessons,
            )
        )

    return enrolled_courses


@router.get("/progress/{course_id}", response_model=CourseProgressResponse)
async def get_course_progress(
    course_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get user's progress in a course."""
    from ...services.learning_service import LearningService

    # Check enrollment
    enrollment = await db.execute(
        select(Enrollment).where(
            Enrollment.user_id == current_user.id, Enrollment.course_id == course_id
        )
    )
    if not enrollment.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="You are not enrolled in this course"
        )

    # Get course with details
    course = await LearningService.get_course_with_details(db, course_id)
    if not course:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Course not found")

    # Calculate progress
    progress = await LearningService.calculate_course_progress(db, current_user.id, course_id)

    # Get next lesson
    next_lesson = await LearningService.get_next_lesson(db, current_user.id, course_id)

    return {
        "course_id": course_id,
        "course_title": course.title,
        **progress,
        "next_lesson_id": next_lesson.id if next_lesson else None,
        "next_lesson_title": next_lesson.title if next_lesson else None,
    }


@router.get("/courses/{course_id}/enroll", response_model=EnrollmentResponse)
async def get_courses__course_id__enroll(
    course_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get current user's enrollment info for a course."""
    result = await db.execute(
        select(Enrollment).where(
            Enrollment.user_id == current_user.id, Enrollment.course_id == course_id
        )
    )
    enrollment = result.scalar_one_or_none()

    if not enrollment:
        raise HTTPException(status_code=404, detail="Not enrolled in this course")

    return enrollment
