# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Volunteer /me/* routes: the current user's milestones, hours, shifts, training, skills, appreciation."""

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import selectinload
from sqlalchemy.ext.asyncio import AsyncSession

from ...core.database import get_db
from ...models.user import User
from ...models.volunteer import (
    AppreciationRecord,
    ShiftSignup,
    TrainingRecord,
    GeneralVolunteerHourLog,
    VolunteerMilestone,
    VolunteerSkill,
)
from ...services.volunteer_service import (
    SkillMatchingService,
)
from .dependencies import require_authenticated
from .volunteers_helpers import _get_current_volunteer

router = APIRouter()


# ============================================================================
# /me/* Aliases — current-user shortcuts that delegate to the underlying logic
# ============================================================================


@router.get("/me/milestones")
async def get_my_milestones(
    current_user: User = Depends(require_authenticated),
    db: AsyncSession = Depends(get_db),
):
    """Get current user's volunteer milestones (empty list if no profile)."""
    volunteer = await _get_current_volunteer(current_user, db)
    if not volunteer:
        return []
    result = await db.execute(
        select(VolunteerMilestone)
        .where(VolunteerMilestone.volunteer_id == volunteer.id)
        .order_by(VolunteerMilestone.achieved_at.desc())
    )
    milestones = result.scalars().all()
    return [
        {
            "id": m.id,
            "milestone_type": m.milestone_type,
            "achievement_value": m.achievement_value,
            "achieved_at": m.achieved_at,
            "celebration_message": m.celebration_message,
        }
        for m in milestones
    ]


@router.get("/me/hours")
async def get_my_hours(
    current_user: User = Depends(require_authenticated),
    db: AsyncSession = Depends(get_db),
):
    """Get current user's volunteer hour logs."""
    volunteer = await _get_current_volunteer(current_user, db)
    if not volunteer:
        return {"logs": [], "total_verified_hours": 0, "pending_hours": 0}
    result = await db.execute(
        select(GeneralVolunteerHourLog)
        .where(GeneralVolunteerHourLog.volunteer_id == volunteer.id)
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


@router.get("/me/hours/summary")
async def get_my_hours_summary(
    current_user: User = Depends(require_authenticated),
    db: AsyncSession = Depends(get_db),
):
    """Get summary of current user's volunteer hours."""
    volunteer = await _get_current_volunteer(current_user, db)
    if not volunteer:
        return {"total_verified_hours": 0, "pending_hours": 0, "total_shifts": 0}
    result = await db.execute(
        select(GeneralVolunteerHourLog).where(GeneralVolunteerHourLog.volunteer_id == volunteer.id)
    )
    logs = result.scalars().all()
    return {
        "total_verified_hours": sum(log.hours for log in logs if log.status == "verified"),
        "pending_hours": sum(log.hours for log in logs if log.status == "submitted"),
        "total_shifts": volunteer.total_shifts or 0,
    }


@router.get("/me/shifts")
async def get_my_shifts(
    current_user: User = Depends(require_authenticated),
    db: AsyncSession = Depends(get_db),
):
    """Get current user's shift signups (with shift details)."""
    volunteer = await _get_current_volunteer(current_user, db)
    if not volunteer:
        return []
    result = await db.execute(
        select(ShiftSignup)
        .where(ShiftSignup.volunteer_id == volunteer.id)
        .options(selectinload(ShiftSignup.shift))
        .order_by(ShiftSignup.signed_up_at.desc())
    )
    signups = result.scalars().all()
    return [
        {
            "id": s.id,
            "shift_id": s.shift_id,
            "status": s.status,
            "signed_up_at": s.signed_up_at,
            "confirmed_at": s.confirmed_at,
            "checked_in_at": s.checked_in_at,
            "checked_out_at": s.checked_out_at,
            "actual_hours": s.actual_hours,
            "shift": {
                "id": s.shift.id,
                "title": s.shift.title,
                "description": s.shift.description,
                "shift_date": s.shift.shift_date,
                "start_time": s.shift.start_time,
                "end_time": s.shift.end_time,
                "location": s.shift.location,
            }
            if s.shift
            else None,
        }
        for s in signups
    ]


@router.get("/me/training")
async def get_my_training(
    current_user: User = Depends(require_authenticated),
    db: AsyncSession = Depends(get_db),
):
    """Get current user's training records."""
    volunteer = await _get_current_volunteer(current_user, db)
    if not volunteer:
        return []
    result = await db.execute(
        select(TrainingRecord)
        .options(selectinload(TrainingRecord.training_type))
        .where(TrainingRecord.volunteer_id == volunteer.id)
    )
    records = result.scalars().all()
    return [
        {
            "id": r.id,
            "training_type_id": r.training_type_id,
            "training_type": r.training_type.name if r.training_type else None,
            "status": r.status,
            "completed_at": r.completed_at,
            "expires_at": r.expires_at,
        }
        for r in records
    ]


@router.get("/me/skills")
async def get_my_skills(
    current_user: User = Depends(require_authenticated),
    db: AsyncSession = Depends(get_db),
):
    """Get current user's volunteer skills."""
    volunteer = await _get_current_volunteer(current_user, db)
    if not volunteer:
        return []
    result = await db.execute(
        select(VolunteerSkill).where(VolunteerSkill.volunteer_id == volunteer.id)
    )
    skills = result.scalars().all()
    return [
        {
            "id": s.id,
            "skill_name": s.skill_name,
            "proficiency_level": s.proficiency_level,
            "years_of_experience": s.years_of_experience,
            "description": s.description,
            "verified": s.verified,
        }
        for s in skills
    ]


@router.get("/me/skill-matches")
async def get_my_skill_matches(
    current_user: User = Depends(require_authenticated),
    db: AsyncSession = Depends(get_db),
):
    """Get current user's skill-matched opportunities."""
    volunteer = await _get_current_volunteer(current_user, db)
    if not volunteer:
        return []
    matches = await SkillMatchingService.match_volunteer_to_opportunities(
        db=db,
        volunteer_id=volunteer.id,
    )
    return [
        {
            "id": m.id,
            "opportunity_id": m.opportunity_id,
            "match_score": m.match_score,
            "matched_skills": m.matched_skills,
            "missing_skills": m.missing_skills,
        }
        for m in matches
    ]


@router.get("/me/appreciation")
async def get_my_appreciation(
    current_user: User = Depends(require_authenticated),
    db: AsyncSession = Depends(get_db),
):
    """Get current user's appreciation history."""
    volunteer = await _get_current_volunteer(current_user, db)
    if not volunteer:
        return []
    result = await db.execute(
        select(AppreciationRecord)
        .where(AppreciationRecord.volunteer_id == volunteer.id)
        .order_by(AppreciationRecord.given_at.desc())
    )
    records = result.scalars().all()
    return [
        {
            "id": r.id,
            "appreciation_type": r.appreciation_type,
            "description": r.description,
            "reason": r.reason,
            "given_at": r.given_at,
            "made_public": r.made_public,
        }
        for r in records
    ]
