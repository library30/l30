# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Public computer usage statistics routes."""

from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import func as sqlfunc

from ...core.database import get_db
from .dependencies import get_current_user
from ...models.computer import (
    Computer,
    ComputerUsageStats,
)
from ...models.user import User

from ...schemas.computer import (
    UsageStatsResponse,
)
from .computer_route_helpers import _STAFF_ROLES

router = APIRouter()


# Usage Statistics Endpoints


@router.get("/computers/{computer_id}/stats", response_model=dict)
async def get_computer_stats(
    computer_id: int,
    days: int = Query(7, ge=1, le=90),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict:
    """Get usage statistics for a computer (staff only)."""
    if not current_user.role in _STAFF_ROLES:
        raise HTTPException(status_code=403, detail="Staff access required")

    from sqlalchemy import select
    from datetime import timedelta

    computer = await db.get(Computer, computer_id)
    if not computer:
        raise HTTPException(status_code=404, detail="Computer not found")

    # Get stats for the requested period
    date_from = datetime.now() - timedelta(days=days)

    query = (
        select(ComputerUsageStats)
        .where(ComputerUsageStats.computer_id == computer_id)
        .where(ComputerUsageStats.date >= date_from)
        .order_by(ComputerUsageStats.date.desc())
    )

    result = await db.execute(query)
    stats = list(result.scalars())

    return {
        "computer_id": computer_id,
        "computer_name": computer.name,
        "period_days": days,
        "stats": [UsageStatsResponse.model_validate(s) for s in stats],
    }


@router.get("/stats/system")
async def get_system_stats(
    days: int = Query(7, ge=1, le=90),
    branch_id: Optional[int] = Query(None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict:
    """Get system-wide computer usage statistics (staff only)."""
    if not current_user.role in _STAFF_ROLES:
        raise HTTPException(status_code=403, detail="Staff access required")

    from sqlalchemy import select
    from datetime import timedelta

    date_from = datetime.now() - timedelta(days=days)

    # Get stats for all computers or filtered by branch
    query = select(ComputerUsageStats).where(ComputerUsageStats.date >= date_from)

    if branch_id:
        query = query.join(Computer).where(Computer.branch_id == branch_id)

    result = await db.execute(query)
    all_stats = list(result.scalars())

    # Aggregate statistics
    total_reservations = sum(s.total_reservations for s in all_stats)
    total_sessions = sum(s.completed_sessions for s in all_stats)
    total_minutes = sum(s.total_minutes_used for s in all_stats)
    guest_sessions = sum(s.guest_sessions for s in all_stats)
    cancellations = sum(s.cancelled_reservations for s in all_stats)
    no_shows = sum(s.no_show_count for s in all_stats)

    # Auto-event counts come from the system log so they're independent
    # of the daily-aggregate rollup cadence.
    from ...models.computer import ComputerSystemLog

    auto_q = (
        select(ComputerSystemLog.event_type, sqlfunc.count(ComputerSystemLog.id))
        .where(ComputerSystemLog.created_at >= date_from)
        .where(ComputerSystemLog.event_type.in_(["auto_no_show", "auto_logout"]))
        .group_by(ComputerSystemLog.event_type)
    )
    auto_result = await db.execute(auto_q)
    auto_counts = {row[0]: row[1] for row in auto_result}
    auto_no_shows = auto_counts.get("auto_no_show", 0)
    auto_logouts = auto_counts.get("auto_logout", 0)

    return {
        "period_days": days,
        "total_reservations": total_reservations,
        "total_completed_sessions": total_sessions,
        "total_minutes_used": total_minutes,
        "guest_sessions": guest_sessions,
        "cardholders_sessions": total_sessions - guest_sessions,
        "cancelled_reservations": cancellations,
        "no_show_count": no_shows,
        "auto_no_shows": auto_no_shows,
        "auto_logouts": auto_logouts,
        "average_session_minutes": total_minutes // total_sessions if total_sessions > 0 else 0,
    }
