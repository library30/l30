# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Volunteer routes: milestones, appreciation, configuration, program overview."""

from datetime import datetime, timezone
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import selectinload
from sqlalchemy.ext.asyncio import AsyncSession

from ...core.database import get_db
from ...models.user import User
from ...models.volunteer import (
    AppreciationRecord,
    Volunteer,
    VolunteerApplication,
    GeneralVolunteerHourLog,
    VolunteerMilestone,
    VolunteerRoleCategory,
)
from ...services.volunteer_service import (
    AppreciationService,
)
from .auth import get_current_user
from .dependencies import require_authenticated, require_staff

router = APIRouter()


# ============================================================================
# Milestones & Recognition Endpoints
# ============================================================================


@router.get("/{volunteer_id}/milestones")
async def get_volunteer_milestones(
    volunteer_id: int,
    db: AsyncSession = Depends(get_db),
):
    """Get volunteer milestone achievements."""
    result = await db.execute(
        select(VolunteerMilestone)
        .where(VolunteerMilestone.volunteer_id == volunteer_id)
        .order_by(VolunteerMilestone.achieved_at.desc())
    )
    milestones = result.scalars().all()

    return [
        {
            "id": milestone.id,
            "milestone_type": milestone.milestone_type,
            "achievement_value": milestone.achievement_value,
            "achieved_at": milestone.achieved_at,
            "celebration_message": milestone.celebration_message,
        }
        for milestone in milestones
    ]


# ============================================================================
# Appreciation Tracking Endpoints
# ============================================================================


@router.post("/{volunteer_id}/appreciation", dependencies=[Depends(require_staff)])
async def record_appreciation(
    volunteer_id: int,
    appreciation_type: str,
    description: str,
    reason: Optional[str] = None,
    occasion: Optional[str] = None,
    made_public: bool = False,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Record appreciation for volunteer."""
    try:
        record = await AppreciationService.record_appreciation(
            db=db,
            volunteer_id=volunteer_id,
            appreciation_type=appreciation_type,
            description=description,
            given_by_id=current_user.id,
            reason=reason,
            occasion=occasion,
            made_public=made_public,
        )
        return {
            "id": record.id,
            "volunteer_id": volunteer_id,
            "appreciation_type": appreciation_type,
            "given_at": record.given_at,
            "message": "Appreciation recorded",
        }
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)) from e


@router.get("/{volunteer_id}/appreciation")
async def get_volunteer_appreciation(
    volunteer_id: int,
    db: AsyncSession = Depends(get_db),
):
    """Get appreciation history for volunteer."""
    result = await db.execute(
        select(AppreciationRecord)
        .where(AppreciationRecord.volunteer_id == volunteer_id)
        .order_by(AppreciationRecord.given_at.desc())
    )
    records = result.scalars().all()

    return [
        {
            "id": record.id,
            "appreciation_type": record.appreciation_type,
            "description": record.description,
            "reason": record.reason,
            "given_at": record.given_at,
            "made_public": record.made_public,
        }
        for record in records
    ]


# ============================================================================
# Configuration Endpoints
# ============================================================================


class VolunteerRoleOption(BaseModel):
    key: str
    label: str
    description: str


class SkillLevelOption(BaseModel):
    key: str
    label: str
    description: str


@router.get("/config/roles", response_model=List[VolunteerRoleOption])
async def get_volunteer_roles(
    current_user: User = Depends(require_authenticated),
):
    """Get list of available volunteer role options for form population."""
    role_descriptions = {
        "delivery": "Deliver library materials to home delivery patrons",
        "programming": "Assist with library programs and events",
        "tech_support": "Help patrons with technology and digital resources",
        "shelving": "Shelve returned materials and maintain collection organization",
        "reader_advisory": "Provide reading recommendations and book suggestions",
        "administrative": "Assist with office tasks and administrative support",
        "patron_services": "Help patrons at service desks and answer questions",
        "community_outreach": "Engage with the community and promote library services",
        "cataloging": "Help catalog and process new materials",
        "makerspace": "Assist patrons in makerspaces and with creative technology",
        "other": "Other volunteer opportunities",
    }

    return [
        VolunteerRoleOption(
            key=role.value,
            label=role.value.replace("_", " ").title(),
            description=role_descriptions.get(role.value, ""),
        )
        for role in VolunteerRoleCategory
    ]


@router.get("/config/skill-levels", response_model=List[SkillLevelOption])
async def get_skill_levels(
    current_user: User = Depends(require_authenticated),
):
    """Get list of available skill proficiency levels for form population."""
    levels = [
        SkillLevelOption(
            key="beginner", label="Beginner", description="Just starting out, learning the basics"
        ),
        SkillLevelOption(
            key="intermediate",
            label="Intermediate",
            description="Comfortable with fundamentals, growing experience",
        ),
        SkillLevelOption(
            key="advanced",
            label="Advanced",
            description="Strong proficiency, can work independently",
        ),
        SkillLevelOption(
            key="expert", label="Expert", description="Mastery level, can mentor others"
        ),
    ]

    return levels


# ============================================================================
# Program Overview & Active Volunteers (Staff)
# ============================================================================


@router.get("/program/overview", dependencies=[Depends(require_staff)])
async def get_volunteer_program_overview(
    db: AsyncSession = Depends(get_db),
):
    """Get volunteer program overview stats for staff dashboard."""
    active_count = (
        await db.execute(
            select(func.count()).select_from(
                select(Volunteer).where(Volunteer.status == "active").subquery()
            )
        )
    ).scalar_one()

    pending_count = (
        await db.execute(
            select(func.count()).select_from(
                select(VolunteerApplication)
                .where(VolunteerApplication.status.in_(["submitted", "under_review"]))
                .subquery()
            )
        )
    ).scalar_one()

    first_of_month = datetime.now(timezone.utc).replace(
        day=1, hour=0, minute=0, second=0, microsecond=0
    )
    monthly_hours = (
        await db.execute(
            select(func.coalesce(func.sum(GeneralVolunteerHourLog.hours), 0)).where(
                GeneralVolunteerHourLog.log_date >= first_of_month.date()
            )
        )
    ).scalar_one()

    return {
        "active_volunteers": active_count,
        "pending_applications": pending_count,
        "total_hours_this_month": float(monthly_hours),
    }


@router.get("/roster", dependencies=[Depends(require_staff)])
async def list_active_volunteers(
    db: AsyncSession = Depends(get_db),
):
    """List all volunteers with user info for staff roster view."""
    query = (
        select(Volunteer)
        .options(selectinload(Volunteer.user))
        .order_by(Volunteer.last_active_at.desc().nullslast())
    )
    result = await db.execute(query)
    volunteers = result.scalars().all()

    return {
        "volunteers": [
            {
                "id": v.id,
                "user_id": v.user_id,
                "first_name": v.user.first_name if v.user else None,
                "last_name": v.user.last_name if v.user else None,
                "email": v.user.email if v.user else None,
                "status": v.status,
                "primary_role_category": v.primary_role_category,
                "total_hours": v.total_hours,
                "total_shifts": v.total_shifts,
                "last_active_at": v.last_active_at,
                "start_date": v.start_date,
            }
            for v in volunteers
        ],
    }
