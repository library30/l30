# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Staff dashboard routes for public computers."""

from app.core.logging import get_logger
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func as sqlfunc

from ...core.database import get_db
from .dependencies import get_current_user
from ...models.computer import (
    Computer,
    ComputerReservation,
    ComputerSession,
    GuestPass,
    SessionExtensionRequest,
    ComputerStatus,
    ComputerReservationStatus,
    ExtensionStatus,
)
from ...models.user import User

from ...services import computer_service
from ...services import floor_view_bus
from ...schemas.computer import (
    GuestPassResponse,
    StaffEndSessionRequest,
    StaffBulkActionRequest,
    StaffBulkActionResponse,
    StaffBulkActionResultItem,
)
from ...schemas.computer_booking import (
    ReservationResponse as BookingReservationResponse,
    StaffReservationUpdateRequest,
    StaffExtendRequest,
    SessionResponse as BookingSessionResponse,
)
from .computer_route_helpers import _STAFF_ROLES

logger = get_logger(__name__)
router = APIRouter()


# ── Staff dashboard endpoints ────────────────────────────────────────


@router.get("/staff/floor-view")
async def staff_floor_view(
    branch_id: Optional[int] = Query(None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict:
    """Get all computers with their current session info for staff floor view."""
    if current_user.role not in _STAFF_ROLES:
        raise HTTPException(status_code=403, detail="Staff access required")

    query = select(Computer).where(Computer.is_active == True)
    if branch_id:
        query = query.where(Computer.branch_id == branch_id)
    query = query.order_by(Computer.name)

    result = await db.execute(query)
    computers = list(result.scalars())

    # Get all active reservations (in_session status)
    now = datetime.now(timezone.utc)
    active_q = select(ComputerReservation).where(
        ComputerReservation.status == ComputerReservationStatus.in_session
    )
    active_result = await db.execute(active_q)
    active_reservations = {r.computer_id: r for r in active_result.scalars()}

    # Get patron names for active sessions
    patron_ids = [r.patron_id for r in active_reservations.values() if r.patron_id]
    patron_names = {}
    if patron_ids:
        from ...models.user import User as UserModel

        patron_q = select(UserModel).where(UserModel.id.in_(patron_ids))
        patron_result = await db.execute(patron_q)
        patron_names = {u.id: u.full_name for u in patron_result.scalars()}

    # Get pending extension requests
    pending_ext_q = select(SessionExtensionRequest).where(
        SessionExtensionRequest.status == ExtensionStatus.pending
    )
    pending_ext_result = await db.execute(pending_ext_q)
    # Map by reservation_id for lookup
    pending_extensions = {}
    for ext in pending_ext_result.scalars():
        if ext.reservation_id:
            pending_extensions[ext.reservation_id] = {
                "id": ext.id,
                "extension_minutes": ext.extension_minutes,
                "requested_at": ext.requested_at.isoformat() if ext.requested_at else None,
            }

    floor = []
    for comp in computers:
        entry = {
            "id": comp.id,
            "name": comp.name,
            "computer_number": comp.computer_number,
            "location": comp.location,
            "computer_type": comp.computer_type.value
            if hasattr(comp.computer_type, "value")
            else comp.computer_type,
            "status": comp.status.value if hasattr(comp.status, "value") else comp.status,
            "has_internet": comp.has_internet,
            "has_print_release": comp.has_print_release,
            "max_session_minutes": comp.max_session_minutes,
            "active_session": None,
            "pending_extension": None,
        }

        reservation = active_reservations.get(comp.id)
        if reservation:
            end_time = reservation.extended_until or reservation.reserved_end_time
            remaining = int((end_time - now).total_seconds() / 60) if end_time else 0
            is_overtime = remaining < 0
            patron_name = None
            if reservation.patron_id:
                patron_name = patron_names.get(reservation.patron_id)
            elif reservation.guest_name:
                patron_name = f"{reservation.guest_name} (Guest)"

            entry["active_session"] = {
                "reservation_id": reservation.id,
                "patron_name": patron_name,
                "started_at": reservation.actual_start_time.isoformat()
                if reservation.actual_start_time
                else None,
                "ends_at": end_time.isoformat() if end_time else None,
                "minutes_remaining": max(remaining, 0),
                "is_overtime": is_overtime,
                "minutes_overtime": -remaining if is_overtime else 0,
                "extensions_used": reservation.extensions_used,
                "is_guest": reservation.is_guest_pass,
                "print_jobs_count": reservation.print_jobs_count,
            }

            ext = pending_extensions.get(reservation.id)
            if ext:
                entry["pending_extension"] = ext

        floor.append(entry)

    return {
        "computers": floor,
        "summary": {
            "total": len(floor),
            "available": sum(1 for c in floor if c["status"] == "available"),
            "in_use": sum(1 for c in floor if c["active_session"]),
            "maintenance": sum(1 for c in floor if c["status"] in ("maintenance", "offline")),
            "pending_extensions": len(pending_extensions),
        },
    }


_END_REASON_CATEGORIES = {
    "time_up",
    "patron_left",
    "policy_violation",
    "technical_issue",
    "other",
}

# Window during which staff can undo a force-end via /reopen.
_REOPEN_WINDOW_SECONDS = 60


@router.post("/staff/reservations/{reservation_id}/end-session")
async def staff_end_session_by_reservation(
    reservation_id: int,
    request: StaffEndSessionRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict:
    """Staff force-ends a patron's active computer session.

    Resolves the active ComputerSession for the reservation, records the
    terminating staff member + reason on the session for CIPA audit, frees
    the workstation, and marks the reservation completed.

    Falls back to completing the reservation directly if no session row
    exists (data-recovery path for legacy walk-ins).
    """
    if current_user.role not in _STAFF_ROLES:
        raise HTTPException(status_code=403, detail="Staff access required")

    if request.reason_category not in _END_REASON_CATEGORIES:
        raise HTTPException(
            status_code=400,
            detail=f"reason_category must be one of {sorted(_END_REASON_CATEGORIES)}",
        )

    reservation = await db.get(ComputerReservation, reservation_id)
    if not reservation:
        raise HTTPException(status_code=404, detail="Reservation not found")

    session_q = (
        select(ComputerSession)
        .where(ComputerSession.reservation_id == reservation_id)
        .where(ComputerSession.is_active == True)  # noqa: E712
    )
    session = (await db.execute(session_q)).scalars().first()

    full_reason = (
        f"{request.reason_category}: {request.notes}" if request.notes else request.reason_category
    )

    if session:
        await computer_service.end_session(
            db,
            session.id,
            logoff_reason=f"staff_terminated:{request.reason_category}",
            terminated_by_id=current_user.id,
            termination_reason=full_reason,
        )
    else:
        # No session row exists — reservation got into in_session without
        # a paired ComputerSession. Recover state directly.
        now = datetime.now(timezone.utc)
        reservation.status = ComputerReservationStatus.completed
        reservation.actual_end_time = now
        reservation.cancelled_by = current_user.id
        reservation.cancellation_reason = f"staff_ended:{full_reason}"[:500]
        computer = await db.get(Computer, reservation.computer_id)
        if computer and computer.status in (
            ComputerStatus.in_use,
            ComputerStatus.reserved,
        ):
            computer.status = ComputerStatus.available
        logger.warning(
            "staff_end_session no_active_session reservation_id=%s staff_id=%s reason=%s",
            reservation_id,
            current_user.id,
            full_reason,
        )

    await db.commit()
    await floor_view_bus.publish(
        "session_ended",
        computer_id=reservation.computer_id,
        reservation_id=reservation_id,
        by_staff=True,
    )
    return {
        "ok": True,
        "reservation_id": reservation_id,
        "session_id": session.id if session else None,
        "reason_category": request.reason_category,
    }


@router.post("/staff/sessions/{session_id}/reopen")
async def staff_reopen_session(
    session_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict:
    """Undo a recent staff-initiated session end.

    Only valid within `_REOPEN_WINDOW_SECONDS` of the original end and only
    when the session was staff-terminated (`terminated_by_id` set). Restores
    the session, reservation, and computer state, and writes an audit row.
    """
    if current_user.role not in _STAFF_ROLES:
        raise HTTPException(status_code=403, detail="Staff access required")

    session = await db.get(ComputerSession, session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    if session.is_active:
        raise HTTPException(status_code=400, detail="Session is already active")

    if session.terminated_by_id is None:
        # Patron self-logout or auto timeout — undo isn't appropriate.
        raise HTTPException(
            status_code=400,
            detail="Only staff-terminated sessions can be reopened",
        )

    end_time = session.ended_at or session.actual_end_time
    if end_time is None:
        raise HTTPException(status_code=400, detail="Session has no end timestamp")

    now = datetime.now(timezone.utc)
    seconds_since_end = int((now - end_time).total_seconds())
    if seconds_since_end > _REOPEN_WINDOW_SECONDS:
        raise HTTPException(
            status_code=410,
            detail=f"Undo window expired ({seconds_since_end}s ago)",
        )

    # Restore session
    from ...models.cipa_compliance import ComputerSessionStatus

    session.is_active = True
    session.status = ComputerSessionStatus.ACTIVE
    session.ended_at = None
    session.actual_end_time = None
    session.terminated_by_id = None
    session.termination_reason = None
    session.logoff_reason = None
    session.user_initiated_logout = False

    # Restore reservation
    if session.reservation_id:
        reservation = await db.get(ComputerReservation, session.reservation_id)
        if reservation:
            reservation.status = ComputerReservationStatus.in_session
            reservation.actual_end_time = None

    # Restore computer
    if session.computer_id:
        computer = await db.get(Computer, session.computer_id)
        if computer:
            computer.status = ComputerStatus.in_use

    from ...services import operations_audit_service as ops_audit

    await ops_audit.log_computer_session_reopened(
        db,
        session_id=session.id,
        computer_id=session.computer_id,
        patron_id=session.patron_id,
        reopened_by_id=current_user.id,
        seconds_since_end=seconds_since_end,
    )

    logger.info(
        "computer_session_reopened session_id=%s staff_id=%s seconds_since_end=%s",
        session.id,
        current_user.id,
        seconds_since_end,
    )

    await db.commit()
    await floor_view_bus.publish(
        "session_reopened",
        computer_id=session.computer_id,
        reservation_id=session.reservation_id,
    )
    return {
        "ok": True,
        "session_id": session.id,
        "reservation_id": session.reservation_id,
    }


@router.patch("/staff/reservations/{reservation_id}", response_model=BookingReservationResponse)
async def staff_update_reservation(
    reservation_id: int,
    request: StaffReservationUpdateRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> BookingReservationResponse:
    """Staff reschedule of a reservation's time (move start/end, or set a new end).

    A confirmed reservation can move both ends; an in-session one can only move
    its end (the active session's end + auto-logout follow). Rejects overlaps
    with other reservations on the same computer (409).
    """
    if current_user.role not in _STAFF_ROLES:
        raise HTTPException(status_code=403, detail="Staff access required")

    for dt in (request.reserved_start_time, request.reserved_end_time):
        if dt is not None and dt.tzinfo is None:
            raise HTTPException(
                status_code=400,
                detail="Timestamps must include a timezone offset (e.g. ...Z)",
            )
    if request.reserved_start_time is None and request.reserved_end_time is None:
        raise HTTPException(status_code=400, detail="Provide a new start and/or end time")

    reservation, error = await computer_service.staff_update_reservation(
        db, reservation_id, request.reserved_start_time, request.reserved_end_time
    )
    if error == "not_found":
        raise HTTPException(status_code=404, detail="Reservation not found")
    if error == "closed":
        raise HTTPException(
            status_code=400, detail="Cannot reschedule a completed or cancelled reservation"
        )
    if error == "bad_times":
        raise HTTPException(
            status_code=400, detail="End must be after start; a started session's start cannot move"
        )
    if error == "no_change":
        raise HTTPException(status_code=400, detail="New time is the same as the current time")
    if error == "conflict":
        raise HTTPException(
            status_code=409,
            detail="Requested time conflicts with another reservation on this computer",
        )

    await db.commit()
    if reservation is not None and reservation.status == ComputerReservationStatus.in_session:
        await floor_view_bus.publish(
            "session_extended",
            computer_id=reservation.computer_id,
            reservation_id=reservation.id,
            extra_minutes=0,
        )
    return BookingReservationResponse.model_validate(reservation)


@router.post("/staff/reservations/{reservation_id}/extend", response_model=BookingSessionResponse)
async def staff_extend_session(
    reservation_id: int,
    request: StaffExtendRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> BookingSessionResponse:
    """Staff-granted extension on a reservation's active session (no patron request)."""
    if current_user.role not in _STAFF_ROLES:
        raise HTTPException(status_code=403, detail="Staff access required")

    session_q = (
        select(ComputerSession)
        .where(ComputerSession.reservation_id == reservation_id)
        .where(ComputerSession.is_active == True)  # noqa: E712
    )
    session = (await db.execute(session_q)).scalars().first()
    if session is None:
        raise HTTPException(status_code=404, detail="No active session for this reservation")

    reservation, error = await computer_service.staff_extend_session(
        db, session.id, request.extra_minutes, current_user.id
    )
    if error == "not_found":
        raise HTTPException(status_code=404, detail="Active session not found")
    if error == "no_reservation":
        raise HTTPException(status_code=400, detail="Session is not linked to a reservation")
    if error == "no_end":
        raise HTTPException(status_code=400, detail="Session has no end time to extend")

    await db.commit()
    now = datetime.now(timezone.utc)
    await floor_view_bus.publish(
        "session_extended",
        computer_id=reservation.computer_id,
        reservation_id=reservation.id,
        extra_minutes=request.extra_minutes,
    )
    resp = BookingSessionResponse.model_validate(reservation)
    resp.minutes_remaining = max(int((reservation.reserved_end_time - now).total_seconds() / 60), 0)
    return resp


_BULK_ACTIONS = {"end_sessions", "mark_available", "mark_maintenance", "mark_offline"}

_BULK_STATUS_MAP = {
    "mark_available": ComputerStatus.available,
    "mark_maintenance": ComputerStatus.maintenance,
    "mark_offline": ComputerStatus.offline,
}


@router.post("/staff/bulk", response_model=StaffBulkActionResponse)
async def staff_bulk_action(
    request: StaffBulkActionRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> StaffBulkActionResponse:
    """Apply a single staff action across many computers in one request.

    Per-computer outcomes are returned independently so a partial failure
    (e.g. one row has no active session) doesn't sink the whole batch.
    """
    if current_user.role not in _STAFF_ROLES:
        raise HTTPException(status_code=403, detail="Staff access required")

    if request.action not in _BULK_ACTIONS:
        raise HTTPException(
            status_code=400,
            detail=f"action must be one of {sorted(_BULK_ACTIONS)}",
        )

    if request.action == "end_sessions":
        if request.reason_category not in _END_REASON_CATEGORIES:
            raise HTTPException(
                status_code=400,
                detail="end_sessions requires reason_category",
            )

    ids = list(dict.fromkeys(request.computer_ids))  # dedupe, preserve order

    # Fetch all targeted computers in one query.
    comp_q = select(Computer).where(Computer.id.in_(ids))
    comp_result = await db.execute(comp_q)
    computers_by_id = {c.id: c for c in comp_result.scalars()}

    results: list[StaffBulkActionResultItem] = []
    affected_computer_ids: list[int] = []
    ended_reservation_ids: list[int] = []

    full_reason = (
        f"{request.reason_category}: {request.notes}"
        if request.notes
        else (request.reason_category or "")
    )

    if request.action == "end_sessions":
        # Look up active sessions for the targeted computers once.
        sess_q = (
            select(ComputerSession)
            .where(ComputerSession.computer_id.in_(ids))
            .where(ComputerSession.is_active == True)  # noqa: E712
        )
        sess_result = await db.execute(sess_q)
        sessions_by_computer = {s.computer_id: s for s in sess_result.scalars()}

        for cid in ids:
            if cid not in computers_by_id:
                results.append(
                    StaffBulkActionResultItem(
                        computer_id=cid,
                        success=False,
                        detail="not_found",
                    )
                )
                continue
            session = sessions_by_computer.get(cid)
            if session is None:
                results.append(
                    StaffBulkActionResultItem(
                        computer_id=cid,
                        success=False,
                        detail="no_active_session",
                    )
                )
                continue
            await computer_service.end_session(
                db,
                session.id,
                logoff_reason=f"staff_terminated:{request.reason_category}",
                terminated_by_id=current_user.id,
                termination_reason=full_reason,
            )
            affected_computer_ids.append(cid)
            if session.reservation_id:
                ended_reservation_ids.append(session.reservation_id)
            results.append(
                StaffBulkActionResultItem(
                    computer_id=cid,
                    success=True,
                )
            )
    else:
        target_status = _BULK_STATUS_MAP[request.action]
        for cid in ids:
            computer = computers_by_id.get(cid)
            if computer is None:
                results.append(
                    StaffBulkActionResultItem(
                        computer_id=cid,
                        success=False,
                        detail="not_found",
                    )
                )
                continue
            # Refuse to overwrite an in_use station unless explicitly ending it.
            if (
                computer.status == ComputerStatus.in_use
                and target_status != ComputerStatus.available
            ):
                results.append(
                    StaffBulkActionResultItem(
                        computer_id=cid,
                        success=False,
                        detail="active_session_present",
                    )
                )
                continue
            computer.status = target_status
            affected_computer_ids.append(cid)
            results.append(
                StaffBulkActionResultItem(
                    computer_id=cid,
                    success=True,
                )
            )

    await db.commit()

    # Best-effort live fan-out per affected entity.
    for cid in affected_computer_ids:
        try:
            if request.action == "end_sessions":
                await floor_view_bus.publish(
                    "session_ended",
                    computer_id=cid,
                    by_staff=True,
                    bulk=True,
                )
            else:
                computer = computers_by_id.get(cid)
                await floor_view_bus.publish(
                    "computer_status_changed",
                    computer_id=cid,
                    status=computer.status.value
                    if computer and hasattr(computer.status, "value")
                    else None,
                )
        except Exception:  # noqa: BLE001
            pass

    succeeded = sum(1 for r in results if r.success)
    return StaffBulkActionResponse(
        action=request.action,
        succeeded=succeeded,
        failed=len(results) - succeeded,
        results=results,
    )


@router.get("/staff/reservations")
async def staff_list_reservations(
    status_filter: Optional[str] = Query(None, alias="status"),
    date_filter: Optional[str] = Query(None, alias="date"),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict:
    """List all reservations for staff (not just current user's)."""
    if current_user.role not in _STAFF_ROLES:
        raise HTTPException(status_code=403, detail="Staff access required")

    query = select(ComputerReservation)

    if status_filter:
        query = query.where(ComputerReservation.status == status_filter)

    if date_filter:
        try:
            target_date = datetime.strptime(date_filter, "%Y-%m-%d").replace(tzinfo=timezone.utc)
            day_end = target_date + timedelta(days=1)
            query = query.where(
                ComputerReservation.reserved_start_time >= target_date,
                ComputerReservation.reserved_start_time < day_end,
            )
        except ValueError:
            raise HTTPException(
                status_code=400, detail="Invalid date format, use YYYY-MM-DD"
            ) from None
    else:
        # Default to today
        today = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
        tomorrow = today + timedelta(days=1)
        query = query.where(
            ComputerReservation.reserved_start_time >= today,
            ComputerReservation.reserved_start_time < tomorrow,
        )

    count_q = select(sqlfunc.count()).select_from(query.subquery())
    total = (await db.execute(count_q)).scalar() or 0

    query = query.order_by(ComputerReservation.reserved_start_time).offset(skip).limit(limit)
    result = await db.execute(query)
    reservations = list(result.scalars())

    # Get patron names and computer names
    patron_ids = [r.patron_id for r in reservations if r.patron_id]
    computer_ids = list({r.computer_id for r in reservations})

    patron_names = {}
    if patron_ids:
        from ...models.user import User as UserModel

        p_result = await db.execute(select(UserModel).where(UserModel.id.in_(patron_ids)))
        patron_names = {u.id: u.full_name for u in p_result.scalars()}

    computer_names = {}
    if computer_ids:
        c_result = await db.execute(select(Computer).where(Computer.id.in_(computer_ids)))
        computer_names = {c.id: c.name for c in c_result.scalars()}

    items = []
    for r in reservations:
        patron_name = None
        if r.patron_id:
            patron_name = patron_names.get(r.patron_id)
        elif r.guest_name:
            patron_name = f"{r.guest_name} (Guest)"

        items.append(
            {
                "id": r.id,
                "computer_id": r.computer_id,
                "computer_name": computer_names.get(r.computer_id, "Unknown"),
                "patron_id": r.patron_id,
                "patron_name": patron_name,
                "reserved_start_time": r.reserved_start_time.isoformat()
                if r.reserved_start_time
                else None,
                "reserved_end_time": r.reserved_end_time.isoformat()
                if r.reserved_end_time
                else None,
                "status": r.status.value if hasattr(r.status, "value") else r.status,
                "session_duration_minutes": r.session_duration_minutes,
                "is_guest_pass": r.is_guest_pass,
                "guest_name": r.guest_name,
                "checked_in_at": r.checked_in_at.isoformat() if r.checked_in_at else None,
                "extensions_used": r.extensions_used,
                "print_jobs_count": r.print_jobs_count,
            }
        )

    return {"items": items, "total": total}


@router.get("/staff/guest-passes")
async def staff_list_guest_passes(
    active_only: bool = Query(True),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict:
    """List all guest passes for staff."""
    if current_user.role not in _STAFF_ROLES:
        raise HTTPException(status_code=403, detail="Staff access required")

    query = select(GuestPass)
    if active_only:
        query = query.where(GuestPass.is_active == True)

    count_q = select(sqlfunc.count()).select_from(query.subquery())
    total = (await db.execute(count_q)).scalar() or 0

    query = query.order_by(GuestPass.issued_at.desc()).offset(skip).limit(limit)
    result = await db.execute(query)
    passes = list(result.scalars())

    return {
        "items": [GuestPassResponse.model_validate(p) for p in passes],
        "total": total,
    }
