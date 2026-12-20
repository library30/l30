# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Book drop check-in session routes."""

from app.core.logging import get_logger
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from ...core.database import get_db
from ...core.branch_resolver import label_to_branch_id
from ...models.book_drop import (
    CheckInSessionStatus,
)
from ...models.user import User
from ...schemas.book_drop import (
    CheckInSessionCreate,
    CheckInSessionResponse,
    CheckInSessionSummary,
)
from ...services.book_drop_service import BookDropService
from ...services.batch_checkin_service import BatchCheckInService
from .dependencies import require_staff

logger = get_logger(__name__)

router = APIRouter()


# =============================================================================
# Check-in Sessions
# =============================================================================


@router.post(
    "/sessions", response_model=CheckInSessionResponse, status_code=status.HTTP_201_CREATED
)
async def start_checkin_session(
    data: CheckInSessionCreate,
    staff_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """
    Start a new batch check-in session.

    Creates a session for batch processing. If book_drop_id is provided,
    backdating will be calculated based on the book drop's configuration.
    """
    service = BookDropService(db)

    try:
        session = await service.start_session(
            staff=staff_user,
            branch_location=data.branch_location,
            book_drop_id=data.book_drop_id,
            workstation_id=data.workstation_id,
        )

        # Handle manual backdating override
        if data.backdate_to and not session.book_drop_id:
            session.use_backdating = True
            session.backdate_to = data.backdate_to

        await db.commit()

        logger.info(f"Check-in session started: {session.session_code} by user {staff_user.id}")

        return session

    except Exception as e:
        logger.error(f"Failed to start session: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to start check-in session",
        ) from e


@router.get("/sessions", response_model=list[CheckInSessionSummary])
async def list_sessions(
    branch_location: Optional[str] = Query(None, deprecated=True),
    branch_id: Optional[int] = Query(None),
    status_filter: Optional[CheckInSessionStatus] = Query(None, alias="status"),
    limit: int = Query(20, ge=1, le=100),
    staff_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """List recent check-in sessions.

    branch_id is preferred; branch_location resolves via the canonical map.
    """
    if branch_id is None and branch_location:
        branch_id = label_to_branch_id(branch_location)
    batch_service = BatchCheckInService(db)
    sessions = await batch_service.get_recent_sessions(
        branch_location=branch_location,
        limit=limit,
        branch_id=branch_id,
    )

    # Build summary response with staff names
    results = []
    for session in sessions:
        staff_name = None
        if session.staff:
            staff_name = f"{session.staff.first_name} {session.staff.last_name}"

        results.append(
            CheckInSessionSummary(
                id=session.id,
                session_code=session.session_code,
                branch_id=session.branch_id,
                branch_location=session.branch_location,
                status=session.status,
                started_at=session.started_at,
                ended_at=session.ended_at,
                total_items=session.total_items,
                staff_name=staff_name,
            )
        )

    return results


@router.get("/sessions/active", response_model=list[CheckInSessionResponse])
async def list_active_sessions(
    branch_location: Optional[str] = Query(None, deprecated=True),
    branch_id: Optional[int] = Query(None),
    staff_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """List currently active check-in sessions.

    branch_id is preferred; branch_location resolves via the canonical map.
    """
    if branch_id is None and branch_location:
        branch_id = label_to_branch_id(branch_location)
    batch_service = BatchCheckInService(db)
    sessions = await batch_service.list_active_sessions(
        branch_location=branch_location,
        branch_id=branch_id,
    )
    return sessions


@router.get("/sessions/{session_id}", response_model=CheckInSessionResponse)
async def get_session(
    session_id: int,
    staff_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """Get check-in session details."""
    service = BookDropService(db)
    session = await service.get_session(session_id)

    if not session:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")

    # Calculate success rate
    success_rate = None
    if session.total_items > 0:
        success_rate = session.successful_checkins / session.total_items * 100

    return CheckInSessionResponse(
        id=session.id,
        session_code=session.session_code,
        book_drop_id=session.book_drop_id,
        branch_location=session.branch_location,
        workstation_id=session.workstation_id,
        staff_id=session.staff_id,
        status=session.status,
        started_at=session.started_at,
        ended_at=session.ended_at,
        use_backdating=session.use_backdating,
        backdate_to=session.backdate_to,
        total_items=session.total_items,
        successful_checkins=session.successful_checkins,
        holds_trapped=session.holds_trapped,
        transits_created=session.transits_created,
        exceptions_count=session.exceptions_count,
        success_rate=success_rate,
    )


@router.get("/sessions/{session_id}/summary")
async def get_session_summary(
    session_id: int,
    staff_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """Get detailed session summary with breakdowns."""
    batch_service = BatchCheckInService(db)

    try:
        summary = await batch_service.get_session_summary(session_id)
        return summary
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e)) from e


@router.post("/sessions/{session_id}/end", response_model=CheckInSessionResponse)
async def end_session(
    session_id: int,
    staff_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """End a check-in session."""
    service = BookDropService(db)

    try:
        session = await service.end_session(session_id)
        await db.commit()

        logger.info(f"Session {session.session_code} ended by user {staff_user.id}")
        return session

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to end session: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Failed to end session"
        ) from e
