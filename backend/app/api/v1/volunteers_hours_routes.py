# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Volunteer hour logging and skill routes."""

from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import selectinload
from sqlalchemy.ext.asyncio import AsyncSession

from ...core.database import get_db
from ...core.shortcuts import get_or_404
from ...models.user import User, UserRole
from ...models.volunteer import (
    Volunteer,
    GeneralVolunteerHourLog,
    HourLogStatus,
)
from ...services.volunteer_service import (
    HourLogService,
    SkillMatchingService,
    VolunteerProfileService,
)
from .auth import get_current_user
from .dependencies import require_authenticated, require_staff

router = APIRouter()


# ============================================================================
# Hour Logging Endpoints
# ============================================================================


class HourLogRequest(BaseModel):
    log_date: date
    hours: float = Field(gt=0, le=24)
    activity_type: str
    description: Optional[str] = None
    shift_signup_id: Optional[int] = None


@router.post("/{volunteer_id}/hours/log")
async def log_volunteer_hours(
    volunteer_id: int,
    log_data: HourLogRequest,
    current_user: User = Depends(require_authenticated),
    db: AsyncSession = Depends(get_db),
):
    """Log volunteer hours."""
    try:
        # Verify permission (volunteer or staff)
        volunteer = await VolunteerProfileService.get_volunteer_profile(db, volunteer_id)
        if not volunteer or (
            volunteer.user_id != current_user.id and current_user.role != UserRole.STAFF
        ):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not authorized")

        hour_log = await HourLogService.log_hours(
            db=db,
            volunteer_id=volunteer_id,
            log_date=log_data.log_date,
            hours=log_data.hours,
            activity_type=log_data.activity_type,
            description=log_data.description,
            shift_signup_id=log_data.shift_signup_id,
        )
        return {
            "id": hour_log.id,
            "volunteer_id": volunteer_id,
            "hours": hour_log.hours,
            "status": hour_log.status,
            "message": "Hours logged successfully",
        }
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)) from e


@router.get("/hour-logs", dependencies=[Depends(require_staff)])
async def list_hour_logs_queue(
    status_filter: str = Query("submitted", alias="status"),
    page: int = Query(1, ge=1),
    limit: int = Query(50, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
):
    """Cross-volunteer hour-log queue for staff review, joined to the
    volunteer's user record so staff know whose hours they're looking at."""
    try:
        HourLogStatus(status_filter)  # 400 on junk, not a DB error
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)) from e

    query = (
        select(GeneralVolunteerHourLog)
        .options(selectinload(GeneralVolunteerHourLog.volunteer).selectinload(Volunteer.user))
        .where(GeneralVolunteerHourLog.status == status_filter)
    )

    # Get total count
    count_query = select(func.count()).select_from(query.subquery())
    total = (await db.execute(count_query)).scalar_one()

    # Paginate
    offset = (page - 1) * limit
    query = query.order_by(GeneralVolunteerHourLog.log_date.desc()).offset(offset).limit(limit)

    result = await db.execute(query)
    logs = result.scalars().all()

    return {
        "hour_logs": [
            {
                "id": log.id,
                "volunteer_id": log.volunteer_id,
                "volunteer_name": (
                    f"{log.volunteer.user.first_name or ''} {log.volunteer.user.last_name or ''}".strip()
                    if log.volunteer and log.volunteer.user
                    else None
                ),
                "log_date": log.log_date,
                "hours": log.hours,
                "activity_type": log.activity_type,
                "description": log.description,
                "status": log.status,
            }
            for log in logs
        ],
        "total": total,
        "page": page,
        "limit": limit,
    }


class VerifyHoursRequest(BaseModel):
    verification_notes: Optional[str] = None


@router.post("/hour-logs/{log_id}/verify", dependencies=[Depends(require_staff)])
async def verify_hours(
    log_id: int,
    payload: Optional[VerifyHoursRequest] = None,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Verify volunteer hours."""
    try:
        hour_log = await HourLogService.verify_hours(
            db=db,
            log_id=log_id,
            verifier_id=current_user.id,
            verification_notes=payload.verification_notes if payload else None,
        )
        return {
            "id": hour_log.id,
            "status": hour_log.status,
            "verified_at": hour_log.verified_at,
            "message": "Hours verified successfully",
        }
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)) from e


class RejectHourLogRequest(BaseModel):
    reason: str = Field(min_length=1)


@router.post("/hour-logs/{log_id}/reject", dependencies=[Depends(require_staff)])
async def reject_hours(
    log_id: int,
    payload: RejectHourLogRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Reject a submitted hour log. Requires a reason; does not touch
    Volunteer.total_hours (only verify does)."""
    log = await get_or_404(db, GeneralVolunteerHourLog, log_id, "Hour log not found")
    if log.status != HourLogStatus.submitted:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Only submitted hour logs can be rejected (current status: {log.status})",
        )
    log = await HourLogService.reject_hours(
        db=db, log=log, reason=payload.reason, rejector_id=current_user.id
    )
    return {
        "id": log.id,
        "status": log.status,
        "rejected_reason": log.rejected_reason,
        "rejected_at": log.rejected_at,
        "message": "Hours rejected",
    }


@router.get("/{volunteer_id}/hours")
async def get_volunteer_hours(
    volunteer_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Get volunteer hour logs."""
    result = await db.execute(
        select(GeneralVolunteerHourLog)
        .where(GeneralVolunteerHourLog.volunteer_id == volunteer_id)
        .order_by(GeneralVolunteerHourLog.log_date.desc())
    )
    logs = result.scalars().all()

    total_hours = sum(log.hours for log in logs if log.status == "verified")
    pending_hours = sum(log.hours for log in logs if log.status == "submitted")

    return {
        "logs": [
            {
                "id": log.id,
                "date": log.log_date,
                "hours": log.hours,
                "activity_type": log.activity_type,
                "status": log.status,
            }
            for log in logs
        ],
        "total_verified_hours": total_hours,
        "pending_hours": pending_hours,
    }


# ============================================================================
# Skill Management Endpoints
# ============================================================================


class AddSkillRequest(BaseModel):
    skill_name: str = Field(min_length=1, max_length=255)
    proficiency_level: str = "intermediate"
    years_of_experience: Optional[float] = None
    description: Optional[str] = None


@router.post("/{volunteer_id}/skills")
async def add_volunteer_skill(
    volunteer_id: int,
    skill_data: AddSkillRequest,
    current_user: User = Depends(require_authenticated),
    db: AsyncSession = Depends(get_db),
):
    """Add skill to volunteer profile."""
    # Non-staff can only update their own skills
    if current_user.role not in [
        UserRole.STAFF,
        UserRole.ADMIN,
        UserRole.SUPER_ADMIN,
        UserRole.DIRECTOR,
    ]:
        from ...models.volunteer import Volunteer

        result = await db.execute(select(Volunteer).where(Volunteer.id == volunteer_id))
        vol = result.scalar_one_or_none()
        if not vol or vol.user_id != current_user.id:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not authorized")
    try:
        skill = await SkillMatchingService.add_volunteer_skill(
            db=db,
            volunteer_id=volunteer_id,
            skill_name=skill_data.skill_name,
            proficiency_level=skill_data.proficiency_level,
            years_of_experience=skill_data.years_of_experience,
            description=skill_data.description,
        )
        return {
            "id": skill.id,
            "skill_name": skill.skill_name,
            "proficiency_level": skill.proficiency_level,
            "message": "Skill added",
        }
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)) from e


@router.get("/{volunteer_id}/skill-matches")
async def get_skill_matches(
    volunteer_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Get skill-matched opportunities for volunteer."""
    matches = await SkillMatchingService.match_volunteer_to_opportunities(
        db=db, volunteer_id=volunteer_id
    )

    return [
        {
            "id": match.id,
            "opportunity_id": match.opportunity_id,
            "match_score": match.match_score,
            "matched_skills": match.matched_skills,
            "missing_skills": match.missing_skills,
        }
        for match in matches
    ]
