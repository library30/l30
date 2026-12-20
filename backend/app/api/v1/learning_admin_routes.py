# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Admin course routes."""

from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from ...core.database import get_db
from ...core.shortcuts import get_or_404
from ...models.learning import (
    Course,
    CourseLifecycleStage,
    CourseStageTransition,
    Enrollment,
    Lesson,
    LessonProgress,
    Module,
)
from ...models.user import User
from ...schemas.learning import (
    CourseListItem,
    CourseListItemAdmin,
    CoursePublishToggleRequest,
    CourseStageTransitionHistoryItem,
    CourseStageTransitionRequest,
    LastReviewedBy,
    ReviewQueueResponse,
)
from .dependencies import require_admin, require_staff
from ...services.course_lifecycle_service import (
    ALLOWED_TRANSITIONS,
    EmptyCourseError,
    is_transition_allowed,
    transition_course_stage,
)
from datetime import datetime, timezone
from .learning_helpers import _coerce_lifecycle_stage

router = APIRouter()


def _admin_courses_query():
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

    # Enrollment aggregate: total + completed counts in one pass.
    # completion_count uses Enrollment.completed_at IS NOT NULL — same
    # signal `get_user_completed_courses` (learning_paths.py:135) uses.
    enrollment_counts = (
        select(
            Enrollment.course_id.label("course_id"),
            func.count(Enrollment.id).label("enrollment_count"),
            func.count(Enrollment.completed_at).label("completion_count"),
        )
        .group_by(Enrollment.course_id)
        .subquery()
    )

    # Per-course lesson_progress aggregate: which (enrollee, course) pairs
    # have ANY progress row, and what's the latest activity timestamp.
    progress_per_course = (
        select(
            Module.course_id.label("course_id"),
            LessonProgress.user_id.label("user_id"),
            func.max(func.coalesce(LessonProgress.completed_at, LessonProgress.started_at)).label(
                "last_activity_at"
            ),
        )
        .join(Lesson, Lesson.id == LessonProgress.lesson_id)
        .join(Module, Module.id == Lesson.module_id)
        .group_by(Module.course_id, LessonProgress.user_id)
        .subquery()
    )

    # in_progress_count = enrolled AND not completed AND has at least one
    # lesson_progress row for some lesson in the course.
    in_progress_counts = (
        select(
            Enrollment.course_id.label("course_id"),
            func.count(func.distinct(Enrollment.user_id)).label("in_progress_count"),
        )
        .join(
            progress_per_course,
            (progress_per_course.c.course_id == Enrollment.course_id)
            & (progress_per_course.c.user_id == Enrollment.user_id),
        )
        .where(Enrollment.completed_at.is_(None))
        .group_by(Enrollment.course_id)
        .subquery()
    )

    # last_activity_at for the course is the MAX across ALL progress rows.
    activity_counts = (
        select(
            progress_per_course.c.course_id.label("course_id"),
            func.max(progress_per_course.c.last_activity_at).label("last_activity_at"),
        )
        .group_by(progress_per_course.c.course_id)
        .subquery()
    )

    return (
        select(
            Course,
            func.coalesce(module_counts.c.module_count, 0).label("module_count"),
            func.coalesce(lesson_counts.c.lesson_count, 0).label("lesson_count"),
            func.coalesce(enrollment_counts.c.enrollment_count, 0).label("enrollment_count"),
            func.coalesce(enrollment_counts.c.completion_count, 0).label("completion_count"),
            func.coalesce(in_progress_counts.c.in_progress_count, 0).label("in_progress_count"),
            activity_counts.c.last_activity_at.label("last_activity_at"),
        )
        .options(selectinload(Course.last_reviewed_by))
        .outerjoin(module_counts, Course.id == module_counts.c.course_id)
        .outerjoin(lesson_counts, Course.id == lesson_counts.c.course_id)
        .outerjoin(enrollment_counts, Course.id == enrollment_counts.c.course_id)
        .outerjoin(in_progress_counts, Course.id == in_progress_counts.c.course_id)
        .outerjoin(activity_counts, Course.id == activity_counts.c.course_id)
        .where(Course.deleted_at.is_(None))
    )


def _row_to_admin_item(row, *, now: datetime) -> CourseListItemAdmin:
    course = row[0]
    _coerce_lifecycle_stage(course)
    reviewer = None
    # last_reviewed_by was selectinload'd on the query — accessing it is
    # safe inside the async session (no MissingGreenlet).
    if course.last_reviewed_by is not None:
        reviewer = LastReviewedBy(
            id=course.last_reviewed_by.id,
            display_name=course.last_reviewed_by.full_name,
        )

    # SQLite returns naive datetimes from DateTime(timezone=True) columns;
    # normalise to UTC before comparing against the tz-aware ``now`` to
    # avoid a TypeError on the test DB. PostgreSQL returns tz-aware so
    # this is a no-op on prod.
    review_due_at = course.review_due_at
    if review_due_at is not None and review_due_at.tzinfo is None:
        review_due_at = review_due_at.replace(tzinfo=timezone.utc)
    is_due = (
        course.lifecycle_stage == CourseLifecycleStage.PUBLISHED
        and review_due_at is not None
        and review_due_at < now
    )

    return CourseListItemAdmin(
        **{c.name: getattr(course, c.name) for c in course.__table__.columns},
        module_count=row[1],
        lesson_count=row[2],
        enrollment_count=row[3],
        completion_count=row[4],
        in_progress_count=row[5],
        last_activity_at=row[6],
        last_reviewed_by=reviewer,
        is_review_due=is_due,
    )


@router.get("/admin/courses", response_model=List[CourseListItemAdmin])
async def list_all_courses_admin(
    stage: Optional[str] = Query(
        None,
        description=(
            "Comma-separated lifecycle stages to include (e.g. "
            "'draft,published'). Empty or missing returns all stages."
        ),
    ),
    review_due: bool = Query(
        False,
        description=(
            "If true, returns only published courses whose review_due_at "
            "is in the past — same set as /admin/courses/review-queue.courses."
        ),
    ),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """List all courses including unpublished (staff/admin only).

    Joins per-course aggregates (module + lesson counts, enrollment count,
    completion count, in-progress count, last-activity timestamp,
    last_reviewed_by) in a single SQL round-trip.

    Aggregates are intentionally admin-only — patron-facing /courses
    returns plain CourseListItem so enrollment counts don't leak.

    Query params (added in PR-C2 of admin-courses lifecycle-stages):
      ``stage``       Comma-separated allow-list of lifecycle stages.
                      Unknown values are silently dropped so the FE can
                      ship new stage strings ahead of the BE.
      ``review_due``  Convenience flag equivalent to
                      ``stage=published`` + ``review_due_at < now()``.
                      When both are set, ``stage`` is intersected with
                      "published" so you can't ask for due-draft courses.
    """
    now = datetime.now(timezone.utc)
    query = _admin_courses_query()

    if stage:
        valid = []
        for raw in stage.split(","):
            v = raw.strip()
            if not v:
                continue
            try:
                valid.append(CourseLifecycleStage(v))
            except ValueError:
                # Drop unknown stage tokens. Fail-open keeps the admin
                # list usable when the FE adds a stage before the BE
                # picks it up (extremely unlikely with our enum but the
                # filter shouldn't crash on garbage either).
                continue
        if valid:
            query = query.where(Course.lifecycle_stage.in_(valid))

    if review_due:
        query = query.where(
            Course.lifecycle_stage == CourseLifecycleStage.PUBLISHED,
            Course.review_due_at.is_not(None),
            Course.review_due_at < now,
        )

    result = await db.execute(query.order_by(Course.created_at.desc()))
    rows = result.all()

    return [_row_to_admin_item(row, now=now) for row in rows]


@router.get(
    "/admin/courses/review-queue",
    response_model=ReviewQueueResponse,
)
async def admin_courses_review_queue(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Published courses whose annual review is overdue.

    Same filter as ``GET /admin/courses?review_due=true`` plus two header
    aggregates the FE wants without re-aggregating client-side:
      * ``due_count``       - len(courses)
      * ``soonest_due_at``  - MIN(review_due_at) across the set

    Ordered by review_due_at ASC so the most-stale course is first.
    """
    now = datetime.now(timezone.utc)
    query = (
        _admin_courses_query()
        .where(
            Course.lifecycle_stage == CourseLifecycleStage.PUBLISHED,
            Course.review_due_at.is_not(None),
            Course.review_due_at < now,
        )
        .order_by(Course.review_due_at.asc())
    )

    result = await db.execute(query)
    rows = result.all()

    courses = [_row_to_admin_item(row, now=now) for row in rows]
    soonest = min((c.review_due_at for c in courses if c.review_due_at), default=None)
    return ReviewQueueResponse(
        due_count=len(courses),
        soonest_due_at=soonest,
        courses=courses,
    )


@router.post(
    "/admin/courses/{course_id}/transition",
    response_model=CourseListItemAdmin,
)
async def transition_course_lifecycle_stage(
    course_id: int,
    body: CourseStageTransitionRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    """Transition a course to a new lifecycle stage.

    Admin-only. Writes a CourseStageTransition audit row via
    ``course_lifecycle_service.transition_course_stage`` and returns the
    full ``CourseListItemAdmin`` row so the FE can patch its grid in place.

    Errors:
      * 404 if course missing or soft-deleted.
      * 400 if the requested transition is not in ALLOWED_TRANSITIONS for
        the course's current stage; ``allowed_targets`` is included in
        the error detail so the FE can render "You may move to: X, Y".
      * 400 if transitioning TO ``published`` and the course has no
        lessons (EmptyCourseError from the service).
      * 400 if transitioning TO ``archived`` with enrolled learners
        and ``confirm`` is false; ``enrollment_count`` is included so
        the FE can show "42 learners are enrolled — confirm archive?".
      * 403 non-admin.

    ``lifecycle_stage`` is the single source of truth (PR-C4 dropped
    the legacy ``is_published`` column and its compat shim).
    """
    course = await get_or_404(db, Course, course_id, "Course not found")
    if course.deleted_at is not None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Course not found")
    _coerce_lifecycle_stage(course)

    target = body.to_stage

    # Explicit transition-allowed check up here so the response can
    # include ``allowed_targets``. The service's ValueError doesn't
    # carry that list, and the FE needs it to render the dropdown.
    if not is_transition_allowed(course.lifecycle_stage, target):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "message": (
                    f"Cannot transition course from "
                    f"{course.lifecycle_stage.value} to {target.value}."
                ),
                "allowed_targets": sorted(
                    s.value for s in ALLOWED_TRANSITIONS.get(course.lifecycle_stage, set())
                ),
                "current_stage": course.lifecycle_stage.value,
            },
        )

    # Archive-with-enrollments confirm gate. Counts active + completed
    # enrollment rows (any history with the course); admins should
    # explicitly acknowledge they're archiving a course people touched.
    if target == CourseLifecycleStage.ARCHIVED and not body.confirm:
        enroll_row = await db.execute(
            select(func.count(Enrollment.id)).where(Enrollment.course_id == course_id)
        )
        enrollment_count = enroll_row.scalar_one() or 0
        if enrollment_count > 0:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={
                    "message": (
                        f"Archiving this course will hide it from "
                        f"{enrollment_count} enrolled learner(s). "
                        f"Re-submit with confirm=true to proceed."
                    ),
                    "enrollment_count": enrollment_count,
                    "requires_confirm": True,
                },
            )

    try:
        await transition_course_stage(db, course, target, actor=current_user, note=body.note)
    except EmptyCourseError as exc:
        # Service rolls nothing back (no commit yet); abort cleanly.
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    except ValueError as exc:
        # Defensive: pre-check above should have caught this, but keep
        # the safety net so a future ALLOWED_TRANSITIONS drift can't
        # 500 the endpoint.
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc

    # Single commit covers both the audit row and the course mutation.
    await db.commit()

    # Re-fetch through the shared aggregate helper so the response is
    # exactly the same shape the list endpoint returns. Cheaper than
    # 5 ad-hoc count queries and stays in lockstep with the list logic.
    #
    # ``populate_existing=True`` forces SQLAlchemy to overwrite the
    # in-identity-map Course attributes (notably the ``last_reviewed_by``
    # selectinload). Without it, the just-committed row reuses the old
    # in-session instance whose relationship was never eager-loaded.
    now = datetime.now(timezone.utc)
    result = await db.execute(
        _admin_courses_query()
        .where(Course.id == course_id)
        .execution_options(populate_existing=True)
    )
    row = result.first()
    if row is None:
        # Shouldn't happen — course existed two awaits ago. Belt-and-
        # suspenders: surface a clean 404 instead of an attribute error.
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Course not found")
    return _row_to_admin_item(row, now=now)


@router.get(
    "/admin/courses/{course_id}/transitions",
    response_model=List[CourseStageTransitionHistoryItem],
)
async def list_course_stage_transitions(
    course_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    """Stage-transition audit log for one course, newest first.

    Powers the "Stage history" panel on the course-edit page (PR-C3).
    Single query, no pagination — the transition log per course is
    small (one row per stage change). ``actor`` is selectinload'd to
    dodge the async-property landmine when serializing the nested
    LastReviewedBy on the relationship.
    """
    course = await get_or_404(db, Course, course_id, "Course not found")
    if course.deleted_at is not None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Course not found")

    result = await db.execute(
        select(CourseStageTransition)
        .where(CourseStageTransition.course_id == course_id)
        .options(selectinload(CourseStageTransition.actor))
        .order_by(CourseStageTransition.created_at.desc(), CourseStageTransition.id.desc())
    )
    rows = result.scalars().all()

    return [
        CourseStageTransitionHistoryItem(
            id=row.id,
            from_stage=row.from_stage,
            to_stage=row.to_stage,
            actor=(
                LastReviewedBy(id=row.actor.id, display_name=row.actor.full_name)
                if row.actor is not None
                else None
            ),
            note=row.note,
            created_at=row.created_at,
        )
        for row in rows
    ]


@router.patch(
    "/admin/courses/{course_id}/publish",
    response_model=CourseListItem,
    deprecated=True,
)
async def toggle_course_publish(
    course_id: int,
    body: CoursePublishToggleRequest,
    response: Response,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    """[DEPRECATED] Toggle a course's ``is_published`` flag.

    Kept for one release for FE-cache compatibility. Internally routes
    through ``transition_course_stage`` so the audit log captures the
    transition and the new ``lifecycle_stage`` field stays in sync.

    The mapping is intentionally lossy:
      * ``is_published: true``  -> transition to ``published``.
        Requires the course to currently be a draft; returns 400 with
        ``allowed_targets`` if not. FE should use /transition.
      * ``is_published: false`` -> transition to ``draft``.
        Allowed only from PUBLISHED or ARCHIVED;
        the FE should switch to the /transition endpoint for that path.

    Emits a ``Deprecation: true`` header and a ``Link`` pointing to the
    replacement endpoint.
    """
    course = await get_or_404(db, Course, course_id, "Course not found")
    if course.deleted_at is not None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Course not found")
    _coerce_lifecycle_stage(course)

    to_stage = CourseLifecycleStage.PUBLISHED if body.is_published else CourseLifecycleStage.DRAFT

    # Same allowed-transition pre-check as /transition, so the legacy
    # endpoint can keep returning a clean 400 + allowed_targets instead
    # of bubbling a bare ValueError.
    if not is_transition_allowed(course.lifecycle_stage, to_stage):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "message": (
                    f"Cannot transition course from "
                    f"{course.lifecycle_stage.value} to {to_stage.value} "
                    f"via the deprecated publish-toggle endpoint. Use "
                    f"POST /admin/courses/{course_id}/transition."
                ),
                "allowed_targets": sorted(
                    s.value for s in ALLOWED_TRANSITIONS.get(course.lifecycle_stage, set())
                ),
                "current_stage": course.lifecycle_stage.value,
            },
        )

    try:
        await transition_course_stage(
            db,
            course,
            to_stage,
            actor=current_user,
            note="(via deprecated publish-toggle endpoint)",
        )
    except EmptyCourseError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc

    await db.commit()
    await db.refresh(course)

    # Deprecation headers (RFC 8594 / draft-ietf-httpapi-deprecation-header).
    # ``Deprecation`` is the signal; ``Link`` points at the replacement so
    # API consumers can surface a one-click "use this instead" hint.
    response.headers["Deprecation"] = "true"
    response.headers["Link"] = (
        f'</api/v1/learning/admin/courses/{course_id}/transition>; rel="successor-version"'
    )

    # Module/lesson counts re-computed to preserve the legacy response
    # shape. Aggregates beyond CourseListItem (enrollment_count etc.)
    # remain absent here — clients that need them should call the new
    # admin list endpoint after the transition.
    module_count_row = await db.execute(
        select(func.count(Module.id)).where(Module.course_id == course_id)
    )
    lesson_count_row = await db.execute(
        select(func.count(Lesson.id))
        .join(Module, Module.id == Lesson.module_id)
        .where(Module.course_id == course_id)
    )
    module_count = module_count_row.scalar_one() or 0
    lesson_count = lesson_count_row.scalar_one() or 0

    return CourseListItem(
        **{c.name: getattr(course, c.name) for c in course.__table__.columns},
        module_count=module_count,
        lesson_count=lesson_count,
    )
