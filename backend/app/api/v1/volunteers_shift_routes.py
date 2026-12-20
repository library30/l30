# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Volunteer shift routes."""

from datetime import date
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ...core.database import get_db
from ...core.shortcuts import get_or_404
from ...models.user import User
from ...models.volunteer import (
    VolunteerShift,
    VolunteerRoleCategory,
)
from ...services.volunteer_service import (
    ShiftService,
)
from .auth import get_current_user
from .dependencies import require_authenticated, require_staff
from .volunteers_helpers import _get_current_volunteer

router = APIRouter()


# ============================================================================
# Shift Management Endpoints
# ============================================================================


class ShiftCreateRequest(BaseModel):
    title: str = Field(min_length=1, max_length=255)
    role_category: str
    shift_date: date
    start_time: str
    end_time: str
    duration_hours: float = Field(gt=0)
    description: Optional[str] = None
    location: Optional[str] = None
    volunteers_needed: int = Field(default=1, ge=1)
    required_skills: List[str] = []


@router.post("/shifts", dependencies=[Depends(require_staff)])
async def create_shift(
    shift_data: ShiftCreateRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Create a volunteer shift."""
    try:
        VolunteerRoleCategory(shift_data.role_category)  # 400 on junk, not a DB error
        shift = await ShiftService.create_shift(
            db=db, shift_data=shift_data.model_dump(), created_by_id=current_user.id
        )
        return {
            "id": shift.id,
            "title": shift.title,
            "shift_date": shift.shift_date,
            "volunteers_needed": shift.volunteers_needed,
            "message": "Shift created",
        }
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)) from e


def _serialize_shift(shift: VolunteerShift, *, staff: bool = False) -> dict:
    """Response shaping shared by the patron-facing /shifts list and the
    staff /shifts/staff list. Staff variant adds role_category + cancelled."""
    data = {
        "id": shift.id,
        "title": shift.title,
        "description": shift.description,
        "shift_date": shift.shift_date,
        "start_time": shift.start_time,
        "end_time": shift.end_time,
        "location": shift.location,
        "volunteers_needed": shift.volunteers_needed,
        "volunteers_signed_up": shift.volunteers_signed_up,
        "spots_available": max(0, shift.volunteers_needed - shift.volunteers_signed_up),
    }
    if staff:
        data["role_category"] = shift.role_category
        data["cancelled"] = bool(shift.cancelled)
    return data


def _validate_role_category(role_category: Optional[str]) -> None:
    if role_category is None:
        return
    try:
        VolunteerRoleCategory(role_category)  # 400 on junk, not a DB error
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)) from e


@router.get("/shifts")
async def list_available_shifts(
    role_category: Optional[str] = Query(None),
    from_date: Optional[date] = Query(None),
    page: int = Query(1, ge=1),
    limit: int = Query(50, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
):
    """List available volunteer shifts."""
    _validate_role_category(role_category)

    # isnot(True), not == False: legacy/raw-inserted rows have NULL cancelled,
    # and NULL == False filters them out — every seeded shift was invisible.
    query = select(VolunteerShift).where(VolunteerShift.cancelled.isnot(True))

    if role_category:
        query = query.where(VolunteerShift.role_category == role_category)

    if from_date:
        query = query.where(VolunteerShift.shift_date >= from_date)

    # Get total count
    count_query = select(func.count()).select_from(query.subquery())
    total = (await db.execute(count_query)).scalar_one()

    # Paginate
    offset = (page - 1) * limit
    query = query.order_by(VolunteerShift.shift_date).offset(offset).limit(limit)

    result = await db.execute(query)
    shifts = result.scalars().all()

    return {
        "shifts": [_serialize_shift(shift) for shift in shifts],
        "total": total,
        "page": page,
        "limit": limit,
    }


@router.get("/shifts/staff", dependencies=[Depends(require_staff)])
async def list_shifts_staff(
    role_category: Optional[str] = Query(None),
    from_date: Optional[date] = Query(None),
    include_cancelled: bool = Query(False),
    page: int = Query(1, ge=1),
    limit: int = Query(50, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
):
    """Staff shift list. Unlike the patron-facing /shifts, can optionally
    include cancelled shifts."""
    _validate_role_category(role_category)

    query = select(VolunteerShift)
    if not include_cancelled:
        query = query.where(VolunteerShift.cancelled.isnot(True))

    if role_category:
        query = query.where(VolunteerShift.role_category == role_category)

    if from_date:
        query = query.where(VolunteerShift.shift_date >= from_date)

    count_query = select(func.count()).select_from(query.subquery())
    total = (await db.execute(count_query)).scalar_one()

    offset = (page - 1) * limit
    query = query.order_by(VolunteerShift.shift_date).offset(offset).limit(limit)

    result = await db.execute(query)
    shifts = result.scalars().all()

    return {
        "shifts": [_serialize_shift(shift, staff=True) for shift in shifts],
        "total": total,
        "page": page,
        "limit": limit,
    }


class ShiftUpdateRequest(BaseModel):
    """Partial update: only fields the staff UI actually sends are applied."""

    title: Optional[str] = Field(default=None, min_length=1, max_length=255)
    role_category: Optional[str] = None
    shift_date: Optional[date] = None
    start_time: Optional[str] = None
    end_time: Optional[str] = None
    duration_hours: Optional[float] = Field(default=None, gt=0)
    description: Optional[str] = None
    location: Optional[str] = None
    volunteers_needed: Optional[int] = Field(default=None, ge=1)
    required_skills: Optional[List[str]] = None


@router.patch("/shifts/{shift_id}", dependencies=[Depends(require_staff)])
async def update_shift(
    shift_id: int,
    payload: ShiftUpdateRequest,
    db: AsyncSession = Depends(get_db),
):
    """Edit a volunteer shift (partial update)."""
    shift = await get_or_404(db, VolunteerShift, shift_id, "Shift not found")
    updates = payload.model_dump(exclude_unset=True)
    try:
        if "role_category" in updates:
            VolunteerRoleCategory(updates["role_category"])  # 400 on junk, not a DB error
        shift = await ShiftService.update_shift(db=db, shift=shift, updates=updates)
        return {
            "id": shift.id,
            "title": shift.title,
            "role_category": shift.role_category,
            "shift_date": shift.shift_date,
            "start_time": shift.start_time,
            "end_time": shift.end_time,
            "duration_hours": shift.duration_hours,
            "description": shift.description,
            "location": shift.location,
            "volunteers_needed": shift.volunteers_needed,
            "required_skills": shift.required_skills,
            "message": "Shift updated",
        }
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)) from e


@router.post("/shifts/{shift_id}/cancel", dependencies=[Depends(require_staff)])
async def cancel_shift(
    shift_id: int,
    db: AsyncSession = Depends(get_db),
):
    """Soft-cancel a shift. Signups/history are kept; the patron-facing shift
    list hides it (cancelled.isnot(True))."""
    shift = await get_or_404(db, VolunteerShift, shift_id, "Shift not found")
    shift = await ShiftService.cancel_shift(db=db, shift=shift)
    return {
        "id": shift.id,
        "cancelled": shift.cancelled,
        "message": "Shift cancelled",
    }


@router.post("/shifts/{shift_id}/signup")
async def signup_for_shift(
    shift_id: int,
    current_user: User = Depends(require_authenticated),
    db: AsyncSession = Depends(get_db),
):
    """Sign up for a volunteer shift."""
    try:
        # Get volunteer profile (by user, NOT by primary key — ids diverge)
        volunteer = await _get_current_volunteer(current_user, db)
        if not volunteer:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Volunteer profile not found"
            )

        signup = await ShiftService.signup_for_shift(
            db=db, shift_id=shift_id, volunteer_id=volunteer.id
        )
        return {
            "signup_id": signup.id,
            "shift_id": shift_id,
            "status": signup.status,
            "message": "Successfully signed up for shift",
        }
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)) from e


@router.post("/signups/{signup_id}/confirm", dependencies=[Depends(require_staff)])
async def confirm_shift_signup(
    signup_id: int,
    db: AsyncSession = Depends(get_db),
):
    """Confirm a shift signup."""
    try:
        signup = await ShiftService.confirm_signup(db=db, signup_id=signup_id)
        return {
            "signup_id": signup.id,
            "status": signup.status,
            "confirmed_at": signup.confirmed_at,
            "message": "Shift signup confirmed",
        }
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)) from e
