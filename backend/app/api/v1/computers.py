# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""API endpoints for public computer management."""

from app.core.logging import get_logger
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, WebSocket, WebSocketDisconnect
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func as sqlfunc

from ...core.database import get_db
from ...models.computer import (
    Computer,
    ComputerReservation,
    ComputerStatus,
    ComputerReservationStatus,
)

from ...services import computer_service
from ...services import floor_view_bus
from ...schemas.computer import (
    ComputerResponse,
    ComputerListResponse,
    LabMapStation,
    LabMapResponse,
)
from .computer_guest_routes import router as computer_guest_router
from .computer_waitlist_routes import router as computer_waitlist_router
from .computer_route_helpers import _STAFF_ROLES
from .computer_reservation_routes import router as computer_reservation_router
from .computer_session_routes import router as computer_session_router
from .computer_stats_routes import router as computer_stats_router
from .computer_booking_routes import router as computer_booking_router
from .computer_staff_routes import router as computer_staff_router

logger = get_logger(__name__)
router = APIRouter(prefix="/computers", tags=["computers"])


# Computer Management Endpoints


@router.get("/lab-map", response_model=LabMapResponse)
async def get_lab_map(db: AsyncSession = Depends(get_db)) -> LabMapResponse:
    """Public lab-map: mapped stations with status and est. availability."""
    now = datetime.now(timezone.utc)

    result = await db.execute(
        select(Computer)
        .where(Computer.is_active.is_(True))
        .order_by(Computer.computer_number.asc())
    )
    computers = result.scalars().all()

    CANONICAL_STATUSES = {"available", "in_use", "maintenance", "offline", "reserved"}
    end_expr = sqlfunc.coalesce(
        ComputerReservation.extended_until,
        ComputerReservation.reserved_end_time,
    )

    stations: list[LabMapStation] = []
    for c in computers:
        available_at = None
        if c.status in (ComputerStatus.in_use, ComputerStatus.reserved):
            res_q = (
                select(end_expr.label("effective_end"))
                .where(ComputerReservation.computer_id == c.id)
                .where(
                    ComputerReservation.status.in_(
                        [
                            ComputerReservationStatus.in_session,
                            ComputerReservationStatus.confirmed,
                            ComputerReservationStatus.pending,
                        ]
                    )
                )
                .where(end_expr > now)
                .order_by(end_expr.asc())
                .limit(1)
            )
            row = (await db.execute(res_q)).first()
            if row is not None:
                available_at = row.effective_end
        raw_status = c.status.value if hasattr(c.status, "value") else c.status
        safe_status = raw_status if raw_status in CANONICAL_STATUSES else "offline"
        stations.append(
            LabMapStation(
                id=c.id,
                name=c.name,
                computer_number=c.computer_number,
                location=c.location,
                computer_type=c.computer_type.value
                if hasattr(c.computer_type, "value")
                else c.computer_type,
                status=safe_status,
                map_x=c.map_x,
                map_y=c.map_y,
                map_floor=c.map_floor,
                available_at=available_at,
            )
        )
    return LabMapResponse(stations=stations, generated_at=now)


@router.get("", response_model=ComputerListResponse)
async def list_computers(
    db: AsyncSession = Depends(get_db),
    computer_type: Optional[str] = Query(None),
    branch_id: Optional[int] = Query(None),
    is_active: Optional[bool] = Query(None),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
) -> ComputerListResponse:
    """List available public computers with optional filtering."""
    from sqlalchemy import select

    query = select(Computer)

    if is_active is not None:
        query = query.where(Computer.is_active == is_active)

    if computer_type:
        query = query.where(Computer.computer_type == computer_type)

    if branch_id:
        query = query.where(Computer.branch_id == branch_id)

    query = query.offset(skip).limit(limit)

    result = await db.execute(query)
    computers = list(result.scalars())

    total_count_result = await db.execute(select(sqlfunc.count(Computer.id)))
    total_count = total_count_result.scalar() or 0

    return ComputerListResponse(
        total=total_count,
        skip=skip,
        limit=limit,
        items=[ComputerResponse.model_validate(c) for c in computers],
    )


@router.get("/available")
async def get_available_computers(
    start_time: datetime = Query(...),
    duration_minutes: int = Query(..., gt=0),
    computer_type: Optional[str] = Query(None),
    branch_id: Optional[int] = Query(None),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Get list of available computers for a given time slot."""
    computers = await computer_service.get_available_computers(
        db, start_time, duration_minutes, computer_type, branch_id
    )

    return {
        "available_count": len(computers),
        "computers": [ComputerResponse.model_validate(c) for c in computers],
    }


# Sub-route modules are included in place so FastAPI's match order is unchanged.
router.include_router(computer_reservation_router)
router.include_router(computer_session_router)

# Guest Pass Endpoints

router.include_router(computer_guest_router)

router.include_router(computer_stats_router)
router.include_router(computer_booking_router)

# Enhanced Waitlist Endpoints (using waitlist_service)

router.include_router(computer_waitlist_router)

router.include_router(computer_staff_router)


# ── Single-computer lookup (must be after all /specific routes) ──────


@router.get("/{computer_id}", response_model=ComputerResponse)
async def get_computer(
    computer_id: int,
    db: AsyncSession = Depends(get_db),
) -> Computer:
    """Get details for a specific computer."""
    computer = await db.get(Computer, computer_id)
    if not computer:
        raise HTTPException(status_code=404, detail="Computer not found")
    return computer


@router.get("/{computer_id}/availability")
async def check_computer_availability(
    computer_id: int,
    start_time: datetime = Query(...),
    duration_minutes: int = Query(..., gt=0),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Check if a computer is available for a given time slot."""
    computer = await db.get(Computer, computer_id)
    if not computer:
        raise HTTPException(status_code=404, detail="Computer not found")

    is_available = await computer_service.check_computer_availability(
        db, computer_id, start_time, duration_minutes
    )

    return {"computer_id": computer_id, "is_available": is_available}


# ── Floor View live updates (WebSocket) ───────────────────────────────


def _floor_ws_credentials(
    websocket: WebSocket, query_token: Optional[str]
) -> tuple[Optional[str], Optional[str]]:
    """Extract the staff JWT, preferring the ``bearer`` Sec-WebSocket-Protocol
    subprotocol so the token stays out of URL-logging nginx access logs.

    Returns ``(token, subprotocol_to_accept)``.
    """
    offered = websocket.headers.get("sec-websocket-protocol")
    if offered:
        parts = [p.strip() for p in offered.split(",")]
        if len(parts) >= 2 and parts[0] == "bearer" and parts[1]:
            return parts[1], "bearer"
    if query_token:
        # Legacy clients; remove after one deploy cycle.
        logger.warning(
            "staff_floor_ws token in query string is deprecated; "
            "send it via the bearer Sec-WebSocket-Protocol subprotocol"
        )
        return query_token, None
    return None, None


@router.websocket("/staff/floor/ws")
async def staff_floor_ws(websocket: WebSocket, token: Optional[str] = Query(None)) -> None:
    from ...core.security import verify_token
    from ...core.database import async_session_maker
    from ...models.user import User as UserModel

    token, accept_subprotocol = _floor_ws_credentials(websocket, token)
    if not token:
        await websocket.close(code=1008, reason="invalid_token")
        return

    # Authenticate before accepting so we can close cleanly on bad creds.
    try:
        payload = verify_token(token, check_revocation=True)
        user_id_raw = payload.get("sub")
        if user_id_raw is None:
            await websocket.close(code=1008, reason="invalid_token")
            return
        user_id = int(user_id_raw)
    except Exception:  # noqa: BLE001  # WebSocket auth — close with invalid_token on any decode failure
        await websocket.close(code=1008, reason="invalid_token")
        return

    async with async_session_maker() as db:
        result = await db.execute(select(UserModel).where(UserModel.id == user_id))
        user = result.scalar_one_or_none()

    if user is None or not user.is_active or user.role not in _STAFF_ROLES:
        await websocket.close(code=1008, reason="forbidden")
        return

    # When the client offered the bearer subprotocol we must select it back,
    # or browsers fail the handshake.
    await websocket.accept(subprotocol=accept_subprotocol)
    await floor_view_bus.connect(websocket)
    try:
        await websocket.send_json({"type": "connected"})
        while True:
            # We don't expect inbound messages, but receive_text drains any
            # client-sent keepalives and surfaces disconnects promptly.
            await websocket.receive_text()
    except WebSocketDisconnect:
        pass
    except Exception as exc:  # noqa: BLE001
        logger.warning("staff_floor_ws unexpected error user_id=%s err=%s", user_id, exc)
    finally:
        await floor_view_bus.disconnect(websocket)
