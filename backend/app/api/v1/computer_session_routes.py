# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Public computer session and extension routes."""

from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from ...core.database import get_db
from .dependencies import get_current_user
from ...models.computer import (
    ComputerSession,
    SessionExtensionRequest,
)
from ...models.user import User

from ...services import computer_service
from ...services import session_manager
from ...services import floor_view_bus
from ...schemas.computer import (
    SessionResponse,
    ExtensionRequestResponse,
)
from ...schemas.computer_booking import (
    SessionStartRequest,
    SessionExtendRequest,
    SessionResponse as BookingSessionResponse,
)
from .computer_route_helpers import _STAFF_ROLES

router = APIRouter()


# Session Endpoints (literal routes before parameterized)


@router.post("/sessions/start", response_model=BookingSessionResponse, status_code=201)
async def start_walk_in_session(
    request: SessionStartRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> BookingSessionResponse:
    """Start a walk-in computer session (no prior reservation needed)."""
    reservation = await session_manager.start_session(
        db,
        patron_id=current_user.id,
        computer_id=request.computer_id,
        duration_minutes=request.duration_minutes,
    )

    now = datetime.now(timezone.utc)
    remaining = int((reservation.reserved_end_time - now).total_seconds() / 60)

    await floor_view_bus.publish(
        "session_started",
        computer_id=request.computer_id,
        reservation_id=reservation.id,
    )

    resp = BookingSessionResponse.model_validate(reservation)
    resp.minutes_remaining = max(remaining, 0)
    return resp


@router.get("/sessions/current", response_model=BookingSessionResponse)
async def get_current_session(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> BookingSessionResponse:
    """Get the current patron's active computer session."""
    reservation = await session_manager.get_current_session(db, current_user.id)
    if not reservation:
        raise HTTPException(status_code=404, detail="No active session found")

    now = datetime.now(timezone.utc)
    remaining = int((reservation.reserved_end_time - now).total_seconds() / 60)

    resp = BookingSessionResponse.model_validate(reservation)
    resp.minutes_remaining = max(remaining, 0)
    return resp


@router.post("/sessions/extend", response_model=BookingSessionResponse)
async def extend_current_session(
    request: SessionExtendRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> BookingSessionResponse:
    """Extend the current patron's active session."""
    reservation = await session_manager.extend_session(
        db,
        patron_id=current_user.id,
        extra_minutes=request.extra_minutes,
    )

    now = datetime.now(timezone.utc)
    remaining = int((reservation.reserved_end_time - now).total_seconds() / 60)

    await floor_view_bus.publish(
        "session_extended",
        computer_id=reservation.computer_id,
        reservation_id=reservation.id,
        extra_minutes=request.extra_minutes,
    )

    resp = BookingSessionResponse.model_validate(reservation)
    resp.minutes_remaining = max(remaining, 0)
    return resp


@router.post("/sessions/end", response_model=BookingSessionResponse)
async def end_current_session(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> BookingSessionResponse:
    """End the current patron's active session (logout)."""
    reservation = await session_manager.end_session(db, current_user.id)

    await floor_view_bus.publish(
        "session_ended",
        computer_id=reservation.computer_id,
        reservation_id=reservation.id,
        by_staff=False,
    )

    resp = BookingSessionResponse.model_validate(reservation)
    resp.minutes_remaining = 0
    return resp


@router.get("/sessions/{session_id}", response_model=SessionResponse)
async def get_session(
    session_id: int,
    db: AsyncSession = Depends(get_db),
) -> SessionResponse:
    """Get details for an active session."""
    session = await db.get(ComputerSession, session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    return SessionResponse.model_validate(session)


@router.post("/sessions/{session_id}/end", response_model=SessionResponse)
async def end_session(
    session_id: int,
    reason: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> SessionResponse:
    """End an active session (logout)."""
    session = await db.get(ComputerSession, session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    # Check access (patron or staff)
    if session.patron_id != current_user.id and not current_user.role in _STAFF_ROLES:
        raise HTTPException(status_code=403, detail="Access denied")

    ended_session = await computer_service.end_session(db, session_id, reason or "user_logout")

    await db.commit()
    await floor_view_bus.publish(
        "session_ended",
        computer_id=ended_session.computer_id if ended_session else session.computer_id,
        reservation_id=session.reservation_id,
        by_staff=current_user.id != session.patron_id,
    )
    return SessionResponse.model_validate(ended_session)


# Session Extension Endpoints


@router.post(
    "/sessions/{session_id}/extend", response_model=ExtensionRequestResponse, status_code=201
)
async def request_extension(
    session_id: int,
    extension_minutes: int = Query(..., gt=0),
    db: AsyncSession = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user),
) -> ExtensionRequestResponse:
    """Request to extend a computer session."""
    session = await db.get(ComputerSession, session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    if not session.is_active:
        raise HTTPException(status_code=400, detail="Cannot extend inactive session")

    extension_request = await computer_service.request_session_extension(
        db, session_id, extension_minutes
    )

    if not extension_request:
        raise HTTPException(status_code=400, detail="Extension not allowed or limit reached")

    await db.commit()
    await floor_view_bus.publish(
        "extension_requested",
        computer_id=session.computer_id,
        reservation_id=session.reservation_id,
        extension_id=extension_request.id,
    )
    return ExtensionRequestResponse.model_validate(extension_request)


@router.post("/extensions/{extension_id}/approve", response_model=ExtensionRequestResponse)
async def approve_extension(
    extension_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ExtensionRequestResponse:
    """Approve a session extension request (staff only)."""
    if not current_user.role in _STAFF_ROLES:
        raise HTTPException(status_code=403, detail="Staff access required")

    extension_request = await db.get(SessionExtensionRequest, extension_id)
    if not extension_request:
        raise HTTPException(status_code=404, detail="Extension request not found")

    approved = await computer_service.approve_extension(db, extension_id, current_user.id)

    await db.commit()
    await floor_view_bus.publish(
        "extension_approved",
        reservation_id=extension_request.reservation_id,
        extension_id=extension_id,
    )
    return ExtensionRequestResponse.model_validate(approved)
