# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""
Book Drop and Batch Check-in API Endpoints.

Provides endpoints for:
- Book drop configuration management
- Batch check-in sessions
- Check-in statistics and analytics
- SIP2 device management
- Exception handling

All endpoints require staff authentication.
"""

from app.core.logging import get_logger
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from ...core.database import get_db
from ...core.exceptions import APIError
from ...models.book_drop import (
    BookDropStatus,
    CheckInSession,
    CheckInSessionStatus,
)
from ...models.user import User
from ...schemas.book_drop import (
    BookDropCreate,
    BookDropUpdate,
    BookDropResponse,
)
from ...services.book_drop_service import BookDropService
from .dependencies import require_staff, require_admin

logger = get_logger(__name__)
from .book_drop_session_routes import router as session_router
from .book_drop_checkin_routes import router as checkin_router
from .book_drop_exception_routes import router as exception_router
from .book_drop_sip2_routes import router as sip2_router
from .book_drop_fast_routes import router as fast_router

router = APIRouter(prefix="/book-drop", tags=["book-drop"])


# =============================================================================
# Book Drop Management
# =============================================================================


@router.post("/locations", response_model=BookDropResponse, status_code=status.HTTP_201_CREATED)
async def create_book_drop(
    data: BookDropCreate,
    staff_user: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """
    Create a new book drop location.

    Requires admin role. Book drops represent physical locations where
    patrons can return items outside of regular service hours.
    """
    service = BookDropService(db)

    try:
        book_drop = await service.create_book_drop(
            name=data.name,
            code=data.code,
            branch_location=data.branch_location,
            created_by=staff_user,
            description=data.description,
            physical_location=data.physical_location,
            backdate_mode=data.backdate_mode,
            backdate_fixed_time=data.backdate_fixed_time,
            backdate_hours=data.backdate_hours,
            backdate_days=data.backdate_days,
            processing_start_time=data.processing_start_time,
            processing_end_time=data.processing_end_time,
            exempt_overnight_fines=data.exempt_overnight_fines,
            max_backdate_hours=data.max_backdate_hours,
            sip2_device_id=data.sip2_device_id,
        )
        await db.commit()

        logger.info(f"Book drop created: {book_drop.code} by user {staff_user.id}")
        return book_drop

    except HTTPException:
        raise
    except APIError:
        # e.g. ConflictError (duplicate code) -> handled by the global
        # APIError handler (main.py), which returns the correct status
        # code (409) instead of being swallowed into a generic 500 below.
        raise
    except Exception as e:
        logger.error(f"Failed to create book drop: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Failed to create book drop"
        ) from e


@router.get("/locations", response_model=list[BookDropResponse])
async def list_book_drops(
    branch_location: Optional[str] = Query(None, description="Filter by branch"),
    branch_id: Optional[int] = Query(None, description="Filter by branch FK (preferred)"),
    status_filter: Optional[BookDropStatus] = Query(None, alias="status"),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    staff_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """
    List all book drop locations.

    Supports filtering by branch location and status.
    """
    service = BookDropService(db)
    book_drops, total = await service.list_book_drops(
        branch_location=branch_location, status_filter=status_filter, limit=limit, offset=offset
    )
    return book_drops


@router.get("/locations/{book_drop_id}", response_model=BookDropResponse)
async def get_book_drop(
    book_drop_id: int,
    staff_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """Get a specific book drop by ID."""
    service = BookDropService(db)
    book_drop = await service.get_book_drop(book_drop_id)

    if not book_drop:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Book drop not found")

    return book_drop


@router.patch("/locations/{book_drop_id}", response_model=BookDropResponse)
async def update_book_drop(
    book_drop_id: int,
    data: BookDropUpdate,
    staff_user: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """
    Update book drop configuration.

    Requires admin role.
    """
    service = BookDropService(db)

    try:
        book_drop = await service.update_book_drop(
            book_drop_id, **data.model_dump(exclude_unset=True)
        )
        await db.commit()

        logger.info(f"Book drop {book_drop_id} updated by user {staff_user.id}")
        return book_drop

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to update book drop: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Failed to update book drop"
        ) from e


@router.delete("/locations/{book_drop_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_book_drop(
    book_drop_id: int,
    staff_user: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """
    Delete a book drop location.

    Requires admin role. Will fail if there are active sessions.
    """
    service = BookDropService(db)
    book_drop = await service.get_book_drop(book_drop_id)

    if not book_drop:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Book drop not found")

    # Check for active sessions
    result = await db.execute(
        select(CheckInSession).where(
            CheckInSession.book_drop_id == book_drop_id,
            CheckInSession.status == CheckInSessionStatus.ACTIVE,
        )
    )
    if result.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot delete book drop with active sessions",
        )

    await db.delete(book_drop)
    await db.commit()

    logger.info(f"Book drop {book_drop_id} deleted by user {staff_user.id}")


# Keep extracted route groups at the end to preserve FastAPI match order.
router.include_router(session_router)
router.include_router(checkin_router)
router.include_router(exception_router)
router.include_router(sip2_router)
router.include_router(fast_router)
