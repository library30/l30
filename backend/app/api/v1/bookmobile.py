# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Bookmobile API: public schedule reads and staff stop/visit management."""

from datetime import date, timedelta
from typing import cast

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from ...core.database import get_db
from ...models.user import User
from ...schemas.bookmobile import (
    MAX_REPEAT_DAYS,
    BookmobileListResponse,
    ScheduleResponse,
    StaffStop,
    StaffVisit,
    StopCreate,
    StopUpdate,
    VisitCancel,
    VisitCreate,
    VisitRepeatCreate,
    VisitRepeatResult,
    VisitUpdate,
)
from ...services import bookmobile_service
from .dependencies import require_staff

router = APIRouter(prefix="/bookmobile", tags=["bookmobile"])

DEFAULT_SCHEDULE_DAYS = 28


# ---- Public ----


@router.get("", response_model=BookmobileListResponse)
async def list_bookmobiles(db: AsyncSession = Depends(get_db)):
    now = await bookmobile_service.library_now(db)
    return BookmobileListResponse(
        bookmobiles=await bookmobile_service.list_bookmobiles(db, now.date(), now)
    )


@router.get("/schedule", response_model=ScheduleResponse)
async def get_schedule(
    start: date | None = None,
    end: date | None = None,
    db: AsyncSession = Depends(get_db),
):
    if start is None:
        start = await bookmobile_service.library_today(db)
    if end is None:
        end = start + timedelta(days=DEFAULT_SCHEDULE_DAYS - 1)
    if end < start:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "end must be on or after start")
    if (end - start).days > MAX_REPEAT_DAYS:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"range must be at most {MAX_REPEAT_DAYS} days",
        )
    visits = await bookmobile_service.get_schedule(db, start, end)
    return ScheduleResponse(start=start, end=end, visits=visits)


# ---- Staff: stops ----


@router.get("/stops", response_model=list[StaffStop])
async def list_stops(
    db: AsyncSession = Depends(get_db), current_user: User = Depends(require_staff)
):
    now = await bookmobile_service.library_now(db)
    return await bookmobile_service.list_stops_staff(db, now.date(), now)


@router.post("/stops", response_model=StaffStop, status_code=status.HTTP_201_CREATED)
async def create_stop(
    data: StopCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    return await bookmobile_service.create_stop(db, data)


@router.patch("/stops/{stop_id}", response_model=StaffStop)
async def update_stop(
    stop_id: int,
    data: StopUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    return await bookmobile_service.update_stop(db, stop_id, data)


@router.delete("/stops/{stop_id}", status_code=status.HTTP_204_NO_CONTENT, response_class=Response)
async def delete_stop(
    stop_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    await bookmobile_service.delete_stop(db, stop_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---- Staff: visits ----


@router.get("/stops/{stop_id}/visits", response_model=list[StaffVisit])
async def list_stop_visits(
    stop_id: int,
    from_date: date | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    if from_date is None:
        from_date = await bookmobile_service.library_today(db)
    return await bookmobile_service.list_stop_visits(db, stop_id, from_date)


@router.post(
    "/stops/{stop_id}/visits",
    response_model=StaffVisit,
    status_code=status.HTTP_201_CREATED,
)
async def add_visit(
    stop_id: int,
    data: VisitCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    return await bookmobile_service.add_visit(db, stop_id, data, cast(int, current_user.id))


@router.post(
    "/stops/{stop_id}/visits/repeat",
    response_model=VisitRepeatResult,
    status_code=status.HTTP_201_CREATED,
)
async def repeat_visits(
    stop_id: int,
    data: VisitRepeatCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    return await bookmobile_service.repeat_visits(db, stop_id, data, cast(int, current_user.id))


@router.delete("/stops/{stop_id}/visits")
async def clear_future_visits(
    stop_id: int,
    from_date: date = Query(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    deleted = await bookmobile_service.clear_future_visits(db, stop_id, from_date)
    return {"deleted": deleted}


@router.patch("/visits/{visit_id}", response_model=StaffVisit)
async def move_visit(
    visit_id: int,
    data: VisitUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    return await bookmobile_service.move_visit(db, visit_id, data)


@router.delete(
    "/visits/{visit_id}", status_code=status.HTTP_204_NO_CONTENT, response_class=Response
)
async def delete_visit(
    visit_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    await bookmobile_service.delete_visit(db, visit_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/visits/{visit_id}/cancel", response_model=StaffVisit)
async def cancel_visit(
    visit_id: int,
    data: VisitCancel,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    return await bookmobile_service.cancel_visit(
        db, visit_id, data.reason, cast(int, current_user.id)
    )


@router.post("/visits/{visit_id}/restore", response_model=StaffVisit)
async def restore_visit(
    visit_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    return await bookmobile_service.restore_visit(db, visit_id)
