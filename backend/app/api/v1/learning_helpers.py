# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Shared course helpers for the learning routes."""

from typing import List, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ...models.learning import Course, CourseLifecycleStage, Enrollment
from ...schemas.learning import PrerequisiteCourseInfo, SkillBrief


MAX_PREREQUISITE_DEPTH = 10


async def check_circular_prerequisites(
    db: AsyncSession,
    course_id: int,
    new_prerequisite_ids: List[int],
    visited: Optional[set] = None,
    depth: int = 0,
) -> bool:
    if depth >= MAX_PREREQUISITE_DEPTH:
        return True  # Treat excessively deep chains as circular

    if visited is None:
        visited = set()

    # Direct self-reference check
    if course_id in new_prerequisite_ids:
        return True

    # Check each prerequisite recursively
    for prereq_id in new_prerequisite_ids:
        if prereq_id in visited:
            continue

        visited.add(prereq_id)

        # Get the prerequisite course and its prerequisites
        result = await db.execute(select(Course).where(Course.id == prereq_id))
        prereq_course = result.scalar_one_or_none()

        if prereq_course:
            prereq_prereqs = prereq_course.prerequisite_course_ids or []

            # If course_id is a prerequisite of any of our prerequisites, we have a cycle
            if course_id in prereq_prereqs:
                return True

            # Recursively check deeper levels
            if prereq_prereqs:
                if await check_circular_prerequisites(
                    db, course_id, prereq_prereqs, visited, depth + 1
                ):
                    return True

    return False


async def get_user_completed_course_ids(
    db: AsyncSession, user_id: int, course_ids: List[int]
) -> set:
    if not course_ids:
        return set()

    result = await db.execute(
        select(Enrollment.course_id).where(
            Enrollment.user_id == user_id,
            Enrollment.course_id.in_(course_ids),
            Enrollment.completed_at.isnot(None),
        )
    )
    return {row[0] for row in result.all()}


def _skills_for_course(course: Course) -> List[SkillBrief]:
    out: List[SkillBrief] = []
    for cs in getattr(course, "course_skills", []) or []:
        skill = getattr(cs, "skill", None)
        if skill is None:
            continue
        out.append(
            SkillBrief(
                id=skill.id,
                name=skill.name,
                level_taught=cs.level_taught,
            )
        )
    return out


async def get_prerequisite_courses_with_status(
    db: AsyncSession, prerequisite_ids: List[int], user_id: Optional[int] = None
) -> List[PrerequisiteCourseInfo]:
    if not prerequisite_ids:
        return []

    # Batch fetch all prerequisite courses
    result = await db.execute(select(Course).where(Course.id.in_(prerequisite_ids)))
    prereq_courses = {course.id: course for course in result.scalars().all()}

    # Get completion status if user is provided
    completed_ids = set()
    if user_id:
        completed_ids = await get_user_completed_course_ids(db, user_id, prerequisite_ids)

    # Build response in the order of prerequisite_ids
    prerequisites = []
    for prereq_id in prerequisite_ids:
        course = prereq_courses.get(prereq_id)
        if course:
            prerequisites.append(
                PrerequisiteCourseInfo(
                    id=course.id, title=course.title, completed=prereq_id in completed_ids
                )
            )

    return prerequisites


def _coerce_lifecycle_stage(course: Course) -> None:
    stage = course.lifecycle_stage
    if isinstance(stage, str):
        course.lifecycle_stage = CourseLifecycleStage(stage)
