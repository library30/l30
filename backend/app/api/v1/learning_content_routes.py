# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Module, lesson, and media routes."""

from app.core.logging import get_logger
from io import BytesIO
from typing import List, Literal

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from ...core.database import get_db
from ...core.file_validation import validate_file_size, validate_file_type
from ...core.shortcuts import get_or_404
from ...services.storage_service import get_storage
from ...models.learning import (
    Course,
    CourseLifecycleStage,
    Lesson,
    LessonType,
    Module,
    QuizQuestion,
)
from ...models.user import User
from ...schemas.learning import (
    ModuleCreate,
    ModuleUpdate,
    ModuleResponse,
    LessonCreate,
    LessonUpdate,
    LessonResponse,
    LessonMediaUploadResponse,
    CourseMediaUploadResponse,
)
from .auth import get_current_user
from .dependencies import is_staff_or_admin, require_admin, require_staff

logger = get_logger(__name__)

router = APIRouter()


# ============ MODULES ============


@router.post(
    "/courses/{course_id}/modules",
    response_model=ModuleResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_module(
    course_id: int,
    module_in: ModuleCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Create a new module in a course (staff/admin only)."""
    course_result = await db.execute(select(Course).where(Course.id == course_id))
    if not course_result.scalar_one_or_none():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Course not found")

    if module_in.course_id is not None and module_in.course_id != course_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"course_id in body ({module_in.course_id}) conflicts with URL path ({course_id})",
        )

    module_data = module_in.model_dump()
    module_data["course_id"] = course_id
    module = Module(**module_data)
    db.add(module)
    await db.commit()
    # Re-fetch with selectinload across the whole tree so async serialization
    # doesn't trip MissingGreenlet on relationship access -- ModuleResponse
    # nests LessonResponse, which itself needs `variants`, so a shallow
    # db.refresh(attribute_names=["lessons"]) isn't enough (same idiom as
    # the import_course re-fetch in learning_clone_import_routes.py).
    result = await db.execute(
        select(Module)
        .options(selectinload(Module.lessons).selectinload(Lesson.variants))
        .where(Module.id == module.id)
    )
    return result.scalar_one()


@router.put("/modules/{module_id}", response_model=ModuleResponse)
async def update_module(
    module_id: int,
    module_update: ModuleUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Update a module (staff/admin only)."""
    result = await db.execute(
        select(Module).options(selectinload(Module.lessons)).where(Module.id == module_id)
    )
    module = result.scalar_one_or_none()

    if not module:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Module not found")

    update_data = module_update.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(module, field, value)

    await db.commit()
    # Re-fetch with selectinload across the whole tree so async serialization
    # doesn't trip MissingGreenlet on relationship access -- ModuleResponse
    # nests LessonResponse, which itself needs `variants`, so a shallow
    # db.refresh(attribute_names=["lessons"]) isn't enough: it reloads the
    # `lessons` collection but not each lesson's own `variants` (same idiom
    # as the import_course re-fetch in learning_clone_import_routes.py).
    result = await db.execute(
        select(Module)
        .options(selectinload(Module.lessons).selectinload(Lesson.variants))
        .where(Module.id == module_id)
    )
    return result.scalar_one()


@router.delete("/modules/{module_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_module(
    module_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Delete a module and all its lessons (staff/admin only)."""
    module = await get_or_404(db, Module, module_id, "Module not found")

    await db.delete(module)
    await db.commit()
    return {"message": "Module deleted"}


# ============ LESSONS ============


@router.post(
    "/modules/{module_id}/lessons",
    response_model=LessonResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_lesson(
    module_id: int,
    lesson_in: LessonCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Create a new lesson in a module (staff/admin only)."""
    module_result = await db.execute(select(Module).where(Module.id == module_id))
    if not module_result.scalar_one_or_none():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Module not found")

    if lesson_in.module_id is not None and lesson_in.module_id != module_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"module_id in body ({lesson_in.module_id}) conflicts with URL path ({module_id})",
        )

    lesson_data = lesson_in.model_dump()
    lesson_data["module_id"] = module_id
    lesson = Lesson(**lesson_data)
    db.add(lesson)
    await db.commit()
    # Refresh + eager-load the `variants` relationship so LessonResponse
    # serialization doesn't trip MissingGreenlet on lazy access (same
    # pattern as create_stub_lesson / duplicate_lesson below).
    await db.refresh(lesson, attribute_names=["variants"])
    return lesson


@router.post(
    "/admin/modules/{module_id}/lessons/stub",
    response_model=LessonResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_stub_lesson(
    module_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    """Create a minimal empty lesson (admin authoring stub) -- Wave 1 / W1-B.

    The FE routes the admin into the rich lesson editor after creating a
    stub, so they don't have to fill out the LessonCreate form just to get
    a row to edit. Stubs that the admin never fills in (title=='' AND
    content body empty) get swept nightly after 24h by
    ``app.services.lesson_sweep_service`` -- the sweep emails the course's
    ``created_by_id`` admin first (when not NULL) and defers entirely if
    the daily email cap can't cover the notification batch (per
    ``feedback_l30_email_safeguard_cap_masks_failure``).
    """
    module = await db.get(Module, module_id)
    if not module:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Module not found")
    # Append-at-end: max(sort_order) + 1, defaulting to 0 for the first lesson.
    next_sort = await db.scalar(
        select(func.coalesce(func.max(Lesson.sort_order), -1) + 1).where(
            Lesson.module_id == module_id
        )
    )
    lesson = Lesson(
        module_id=module_id,
        title="",
        lesson_type=LessonType.ARTICLE.value,
        content={"body": ""},
        sort_order=int(next_sort or 0),
    )
    db.add(lesson)
    await db.commit()
    # Refresh + eager-load the `variants` relationship so LessonResponse
    # serialization doesn't trip MissingGreenlet on lazy access. New stubs
    # always have zero variants, but pydantic still reads the attr.
    await db.refresh(lesson, attribute_names=["variants"])
    return lesson


@router.post(
    "/admin/lessons/{lesson_id}/duplicate",
    response_model=LessonResponse,
    status_code=status.HTTP_201_CREATED,
)
async def duplicate_lesson(
    lesson_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    result = await db.execute(
        select(Lesson)
        .options(selectinload(Lesson.variants), selectinload(Lesson.quiz_questions))
        .where(Lesson.id == lesson_id)
    )
    original = result.scalar_one_or_none()
    if not original:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lesson not found")

    next_sort = await db.scalar(
        select(func.coalesce(func.max(Lesson.sort_order), -1) + 1).where(
            Lesson.module_id == original.module_id
        )
    )
    copy = Lesson(
        module_id=original.module_id,
        title=f"{original.title} (copy)",
        lesson_type=original.lesson_type,
        content=dict(original.content),
        estimated_minutes=original.estimated_minutes,
        sensory_notes=original.sensory_notes,
        xp_reward=original.xp_reward,
        sort_order=int(next_sort or 0),
        summary=original.summary,
        visual_aid_url=original.visual_aid_url,
        audio_narration_url=original.audio_narration_url,
        facilitator_notes=original.facilitator_notes,
    )
    db.add(copy)
    await db.flush()

    for q in original.quiz_questions:
        db.add(
            QuizQuestion(
                lesson_id=copy.id,
                question_text=q.question_text,
                question_type=q.question_type,
                options=list(q.options) if q.options else None,
                explanation=q.explanation,
                sort_order=q.sort_order,
            )
        )

    await db.commit()
    await db.refresh(copy, attribute_names=["variants"])
    return copy


@router.put("/lessons/{lesson_id}", response_model=LessonResponse)
async def update_lesson(
    lesson_id: int,
    lesson_update: LessonUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Update a lesson (staff/admin only)."""
    result = await db.execute(
        select(Lesson).options(selectinload(Lesson.variants)).where(Lesson.id == lesson_id)
    )
    lesson = result.scalar_one_or_none()

    if not lesson:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lesson not found")

    update_data = lesson_update.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(lesson, field, value)

    await db.commit()
    # Refresh + eager-load `variants` so LessonResponse serialization
    # doesn't trip MissingGreenlet on lazy access (commit expires the
    # selectinload above; same pattern as create_stub_lesson / duplicate_lesson).
    await db.refresh(lesson, attribute_names=["variants"])
    return lesson


@router.delete("/lessons/{lesson_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_lesson(
    lesson_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Delete a lesson (staff/admin only)."""
    lesson = await get_or_404(db, Lesson, lesson_id, "Lesson not found")

    await db.delete(lesson)
    await db.commit()
    return {"message": "Lesson deleted"}


@router.post(
    "/lessons/{lesson_id}/media",
    response_model=LessonMediaUploadResponse,
    status_code=status.HTTP_201_CREATED,
)
async def upload_lesson_media(
    lesson_id: int,
    media_type: Literal["visual_aid", "audio"] = Query(...),
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Upload a visual aid (image) or audio narration for a lesson.

    Returns the public URL. The caller is responsible for persisting it on
    the lesson via PUT /lessons/{lesson_id} (visual_aid_url / audio_narration_url).
    """
    lesson = await get_or_404(db, Lesson, lesson_id, "Lesson not found")

    # Read in chunks with early size bailout to prevent memory exhaustion
    from app.core.file_validation import MAX_FILE_SIZES

    size_limit = MAX_FILE_SIZES.get(
        "audio" if media_type == "audio" else "image", MAX_FILE_SIZES["default"]
    )
    chunks = []
    total = 0
    while True:
        chunk = await file.read(64 * 1024)  # 64KB chunks
        if not chunk:
            break
        total += len(chunk)
        if total > size_limit:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail="File too large",
            )
        chunks.append(chunk)
    content = b"".join(chunks)
    detected_mime = validate_file_type(content[:16], file.filename or "upload")

    if media_type == "visual_aid":
        if detected_mime is None or not detected_mime.startswith("image/"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Visual aid must be an image (PNG, JPEG, GIF, WebP)",
            )
        size_category = "image"
    else:  # audio
        if detected_mime is None or not detected_mime.startswith("audio/"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Audio must be MP3, WAV, or Ogg",
            )
        size_category = "audio"

    if not validate_file_size(len(content), size_category):
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="File too large",
        )

    storage = get_storage()
    storage_key = storage.generate_unique_key(
        prefix=f"lesson-media/{lesson_id}/{media_type}",
        filename=file.filename or "upload",
    )
    storage_path, _hash, _size = await storage.upload_file(
        file_data=BytesIO(content),
        key=storage_key,
        content_type=detected_mime,
    )

    logger.info(
        "Lesson media upload: user_id=%s lesson_id=%s media_type=%s mime=%s size=%s",
        current_user.id,
        lesson_id,
        media_type,
        detected_mime,
        len(content),
    )

    return LessonMediaUploadResponse(media_type=media_type, url=storage_path)


@router.post(
    "/courses/{course_id}/media",
    response_model=CourseMediaUploadResponse,
    status_code=status.HTTP_201_CREATED,
)
async def upload_course_media(
    course_id: int,
    media_type: Literal["thumbnail"] = Query(...),
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Upload a course thumbnail (image). Returns the public URL.

    The caller persists it on the course via PUT /courses/{course_id}
    (thumbnail_url). Mirrors upload_lesson_media.
    """
    await get_or_404(db, Course, course_id, "Course not found")

    from app.core.file_validation import MAX_FILE_SIZES

    size_limit = MAX_FILE_SIZES.get("image", MAX_FILE_SIZES["default"])
    chunks = []
    total = 0
    while True:
        chunk = await file.read(64 * 1024)
        if not chunk:
            break
        total += len(chunk)
        if total > size_limit:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail="File too large",
            )
        chunks.append(chunk)
    content = b"".join(chunks)
    detected_mime = validate_file_type(content[:16], file.filename or "upload")

    if detected_mime is None or not detected_mime.startswith("image/"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Thumbnail must be an image (PNG, JPEG, GIF, WebP)",
        )

    if not validate_file_size(len(content), "image"):
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="File too large",
        )

    storage = get_storage()
    storage_key = storage.generate_unique_key(
        prefix=f"course-media/{course_id}/thumbnail",
        filename=file.filename or "upload",
    )
    storage_path, _hash, _size = await storage.upload_file(
        file_data=BytesIO(content),
        key=storage_key,
        content_type=detected_mime,
    )

    logger.info(
        "Course media upload: user_id=%s course_id=%s mime=%s size=%s",
        current_user.id,
        course_id,
        detected_mime,
        len(content),
    )

    return CourseMediaUploadResponse(media_type=media_type, url=storage_path)


@router.get("/courses/{course_id}/modules", response_model=List[ModuleResponse])
async def get_courses__course_id__modules(
    course_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get all modules for a course."""
    course_result = await db.execute(select(Course).where(Course.id == course_id))
    course = course_result.scalar_one_or_none()

    if not course:
        raise HTTPException(status_code=404, detail="Course not found")

    if course.lifecycle_stage != CourseLifecycleStage.PUBLISHED and not is_staff_or_admin(
        current_user
    ):
        raise HTTPException(status_code=404, detail="Course not found")

    modules_result = await db.execute(
        select(Module)
        .options(selectinload(Module.lessons))
        .where(Module.course_id == course_id)
        .order_by(Module.sort_order)
    )
    modules = modules_result.scalars().all()

    return modules
