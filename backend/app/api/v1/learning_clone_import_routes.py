# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Course clone and import routes."""

from app.core.logging import get_logger
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from ...core.database import get_db
from ...models.learning import Course, CourseLifecycleStage, Lesson, Module, QuizQuestion
from ...models.user import User
from ...schemas.learning import (
    CourseCloneRequest,
    CourseImportPayload,
    CourseImportResponse,
    CourseListItem,
)
from .dependencies import require_admin

logger = get_logger(__name__)

router = APIRouter()


@router.post(
    "/admin/courses/{course_id}/clone",
    response_model=CourseListItem,
    status_code=status.HTTP_201_CREATED,
)
async def clone_course(
    course_id: int,
    payload: CourseCloneRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    """Deep-clone a course into a new draft (admin only).

    Behavior:
      * Copies all course-level metadata except identity/audit fields and
        `lifecycle_stage` (the clone always starts as a draft via the
        column server-default).
      * Deep-copies every module and its lessons, preserving sort_order.
      * Skips enrollments, lesson_progress, and certificates - the clone is
        a fresh seasonal re-run, not a learner-state migration.
      * Wraps the whole operation in a single transaction; if any step
        fails, nothing is persisted.

    Note on `include_unpublished_lessons`: lessons currently have no
    publish flag in the data model, so this parameter is accepted but
    has no effect today. It's reserved for when per-lesson publish state
    lands. All lessons are copied regardless of the value.
    """
    # Eager-load modules + lessons to avoid MissingGreenlet during the copy.
    source_q = (
        select(Course)
        .where(Course.id == course_id, Course.deleted_at.is_(None))
        .options(selectinload(Course.modules).selectinload(Module.lessons))
    )
    source = (await db.execute(source_q)).scalar_one_or_none()
    if source is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Course not found")

    new_title = payload.new_title.strip()
    if not (3 <= len(new_title) <= 200):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Title must be 3-200 characters",
        )

    # Duplicate-title check against live courses (ignore soft-deleted).
    dup_q = select(Course.id).where(
        func.lower(Course.title) == new_title.lower(),
        Course.deleted_at.is_(None),
    )
    if (await db.execute(dup_q)).scalar_one_or_none() is not None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="A course with that title already exists",
        )

    # Build the clone inside a single transaction. SQLAlchemy's AsyncSession
    # already runs inside an implicit transaction; on exception we roll
    # back explicitly so callers get a clean DB state, no orphan rows.
    new_course = Course(
        title=new_title,
        description=source.description,
        thumbnail_url=source.thumbnail_url,
        access_level=source.access_level,
        difficulty=source.difficulty,
        estimated_minutes=source.estimated_minutes,
        sensory_warning=source.sensory_warning,
        quiz_passing_threshold=source.quiz_passing_threshold,
        xp_reward=source.xp_reward,
        prerequisite_course_ids=list(source.prerequisite_course_ids or []),
        duration_days=source.duration_days,
        # Wave 1 (course-authoring friction strip): the clone is owned by the
        # admin who triggered the clone, NOT the source course's creator.
        # The new draft is the caller's now — they will iterate on it.
        created_by_id=current_user.id,
    )
    db.add(new_course)

    try:
        # Flush so new_course.id is populated for FK assignments.
        await db.flush()

        for src_module in source.modules:
            new_module = Module(
                course_id=new_course.id,
                title=src_module.title,
                description=src_module.description,
                sort_order=src_module.sort_order,
            )
            db.add(new_module)
            await db.flush()

            # `payload.include_unpublished_lessons` is accepted but ignored
            # - see endpoint docstring.
            for src_lesson in src_module.lessons:
                new_lesson = Lesson(
                    module_id=new_module.id,
                    title=src_lesson.title,
                    lesson_type=src_lesson.lesson_type,
                    content=src_lesson.content,
                    estimated_minutes=src_lesson.estimated_minutes,
                    sensory_notes=src_lesson.sensory_notes,
                    xp_reward=src_lesson.xp_reward,
                    sort_order=src_lesson.sort_order,
                    summary=src_lesson.summary,
                    visual_aid_url=src_lesson.visual_aid_url,
                    audio_narration_url=src_lesson.audio_narration_url,
                    preferred_break_interval=src_lesson.preferred_break_interval,
                    facilitator_notes=src_lesson.facilitator_notes,
                )
                db.add(new_lesson)

        await db.commit()
    except HTTPException:
        # Re-raise FastAPI errors as-is after rolling back.
        await db.rollback()
        raise
    except Exception:
        # Anything else (DB constraint, programming error, etc.) becomes a
        # 500 — but the rollback guarantees no partial clone is persisted.
        # Capture source_id up front so logging doesn't trigger a fresh
        # ORM load on a session that's mid-recovery.
        failed_source_id = course_id
        try:
            await db.rollback()
        except Exception:
            # Defensive: rollback can itself fail on an already-broken
            # connection (e.g. greenlet boundary). The original error is
            # still the meaningful one — surface that.
            logger.exception(
                "Rollback after clone failure also raised for source %s",
                failed_source_id,
            )
        logger.exception("Course clone failed for source course_id=%s", failed_source_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Course clone failed; no changes persisted",
        ) from None

    # Compute counts for the response - cheap, the clone is fresh.
    module_count = len(source.modules)
    lesson_count = sum(len(m.lessons) for m in source.modules)

    await db.refresh(new_course)
    return CourseListItem(
        **{c.name: getattr(new_course, c.name) for c in new_course.__table__.columns},
        module_count=module_count,
        lesson_count=lesson_count,
    )


# ============ BULK IMPORT (Wave 1 / W1-D) ============


@router.post(
    "/admin/courses/import",
    response_model=CourseImportResponse,
    status_code=status.HTTP_201_CREATED,
)
async def import_course(
    body: CourseImportPayload,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    """All-or-nothing nested course import (Wave 1 / W1-D).

    Replaces the client-side bulk-import orchestration in
    AdminCourseBulkImportPage (which fired 5+ sequential POSTs and left
    orphans on mid-stream failure). Single transaction: any error rolls
    back the whole tree.

    Behavior:
      * Always lands in `draft` (Pydantic Literal["draft"] on target_stage
        rejects 'published' with 422 — publishing must go through
        /admin/courses/{id}/transition to keep the audit trail intact).
      * Duplicate title (case-insensitive, ignoring soft-deleted) → 422
        BEFORE any insert, mirroring clone_course's pre-check convention.
      * IntegrityError → 409 as defensive belt-and-suspenders (the
        pre-check should catch the title case; this catches anything
        else, e.g. an FK that fails at flush time).
      * created_by_id populated from current_user.id (Task 1 column).
      * sort_order is client-supplied at every level — import order is
        meaningful.
      * Response uses selectinload across Course→Module→Lesson→QuizQuestion
        so async Pydantic serialization doesn't trip MissingGreenlet
        (per feedback_l30_async_property_landmine).
    """
    # 1) Duplicate-title pre-check (mirrors clone_course above).
    #    Live courses only — soft-deleted titles don't collide.
    incoming_title = body.course.title.strip()
    dup_q = select(Course.id).where(
        func.lower(Course.title) == incoming_title.lower(),
        Course.deleted_at.is_(None),
    )
    if (await db.execute(dup_q)).scalar_one_or_none() is not None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="A course with that title already exists",
        )

    # 2) Validate prerequisite IDs exist (mirrors the prerequisite check in create_course, learning.py).
    prereq_ids = body.course.prerequisite_course_ids or []
    if prereq_ids:
        prereq_result = await db.execute(select(Course.id).where(Course.id.in_(prereq_ids)))
        existing_prereq_ids = {row[0] for row in prereq_result.all()}
        missing_ids = set(prereq_ids) - existing_prereq_ids
        if missing_ids:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"The following prerequisite course IDs do not exist: {sorted(missing_ids)}"
                ),
            )

    # 3) Build the tree inside a single transaction.
    course_id: Optional[int] = None
    try:
        course = Course(
            title=body.course.title,
            description=body.course.description,
            thumbnail_url=body.course.thumbnail_url,
            access_level=body.course.access_level,
            difficulty=body.course.difficulty,
            estimated_minutes=body.course.estimated_minutes,
            sensory_warning=body.course.sensory_warning,
            quiz_passing_threshold=body.course.quiz_passing_threshold,
            prerequisite_course_ids=body.course.prerequisite_course_ids,
            duration_days=body.course.duration_days,
            lifecycle_stage=CourseLifecycleStage.DRAFT,
            created_by_id=current_user.id,
        )
        db.add(course)
        await db.flush()
        course_id = course.id

        for mod in body.modules:
            module = Module(
                course_id=course.id,
                title=mod.title,
                description=mod.description,
                sort_order=mod.sort_order,
            )
            db.add(module)
            await db.flush()

            for lsn in mod.lessons:
                # Wave 1 W1-D: lesson import surface is intentionally narrow (title/lesson_type/
                # sort_order/content). xp_reward, summary, preferred_break_interval flow via
                # the rich editor (W2-A) only. Widen LessonBase + this constructor together
                # when the import wizard grows beyond the minimal-shape contract.
                # lesson_type is a LessonType enum from Pydantic — store its
                # string value (the Lesson.lesson_type column is String, not
                # SQLEnum, per the model).
                lesson = Lesson(
                    module_id=module.id,
                    title=lsn.title,
                    lesson_type=(
                        lsn.lesson_type.value
                        if hasattr(lsn.lesson_type, "value")
                        else lsn.lesson_type
                    ),
                    content=lsn.content,
                    estimated_minutes=lsn.estimated_minutes,
                    sensory_notes=lsn.sensory_notes,
                    sort_order=lsn.sort_order,
                    facilitator_notes=lsn.facilitator_notes,
                    visual_aid_url=lsn.visual_aid_url,
                    audio_narration_url=lsn.audio_narration_url,
                )
                db.add(lesson)
                await db.flush()

                for q in lsn.quiz_questions:
                    question = QuizQuestion(
                        lesson_id=lesson.id,
                        question_text=q.question_text,
                        question_type=q.question_type,
                        options=[opt.model_dump() for opt in q.options],
                        explanation=q.explanation,
                        sort_order=q.sort_order,
                    )
                    db.add(question)

        await db.commit()

    except IntegrityError as exc:
        await db.rollback()
        # Title-as-uniqueness is pre-checked above; remaining IntegrityErrors
        # are likely FK or any future unique constraints. 409 is the right
        # signal for the FE to surface "collision" without retrying.
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc.orig),
        ) from exc
    except HTTPException:
        await db.rollback()
        raise
    except Exception:
        await db.rollback()
        logger.exception("Bulk course import failed; rolled back")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Course import failed; no changes persisted",
        ) from None

    # 4) Re-fetch with selectinload across the whole tree so async
    #    serialization doesn't trip MissingGreenlet on relationship access.
    result = await db.execute(
        select(Course)
        .where(Course.id == course_id)
        .options(
            selectinload(Course.modules)
            .selectinload(Module.lessons)
            .selectinload(Lesson.quiz_questions),
        )
    )
    return result.scalar_one()
