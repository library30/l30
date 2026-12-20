# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""
Comprehensive Volunteer Management API Endpoints

Provides endpoints for:
- Volunteer application and onboarding
- Background check tracking
- Training completion records
- Shift scheduling and sign-up
- Hour logging and verification
- Recognition milestones
- Skill matching to opportunities
- Volunteer appreciation tracking
"""

from datetime import date
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ...core.database import get_db
from ...models.user import User
from ...models.volunteer import (
    VolunteerApplication,
    VolunteerRoleCategory,
)
from ...services.volunteer_service import (
    VolunteerApplicationService,
)
from .dependencies import require_authenticated
from fastapi import Depends
from .volunteers_helpers import _get_current_volunteer
from .volunteers_me_routes import router as me_router
from .volunteers_review_routes import router as review_router
from .volunteers_shift_routes import router as shift_router
from .volunteers_hours_routes import router as hours_router
from .volunteers_recognition_routes import router as recognition_router

router = APIRouter(prefix="/volunteers", tags=["volunteers"])


# ============================================================================
# Volunteer Application Endpoints
# ============================================================================

# Public-form interest labels -> VolunteerRoleCategory values. preferred_roles
# feeds Volunteer.primary_role_category on approval, which is a DB enum.
INTEREST_TO_ROLE_CATEGORY = {
    "Shelving & Sorting": "shelving",
    "Event Support": "programming",
    "Storytime Helper": "programming",
    "Reading Buddy": "reader_advisory",
    "Tech Help": "tech_support",
    "Outreach & Delivery": "community_outreach",
    "Garden & Grounds": "other",
    "Translation": "patron_services",
    "Special Projects": "other",
}


class VolunteerApplyRequest(BaseModel):
    """Accepts both the model's field names and the public /volunteer/apply
    form's names (interests/availability/skills/phone/address). The form's
    identity fields (first_name/last_name/email) are ignored — the applicant
    is the authenticated user. Extra keys are ignored, never splatted into
    the ORM model (the raw-dict passthrough 500'd every real submission)."""

    why_volunteer: str = Field(min_length=1)
    background_check_consent: bool
    preferred_roles: List[str] = []
    interests: List[str] = []  # form alias for preferred_roles
    preferred_days: List[str] = []
    availability: Optional[str] = None  # form alias: "Weekday mornings; Evenings"
    availability_hours_per_week: int = Field(default=0, ge=0)
    previous_volunteer_experience: Optional[str] = None
    volunteer_start_date: Optional[date] = None
    expected_duration_months: Optional[int] = None
    can_drive: bool = False
    has_vehicle: bool = False
    references_provided: bool = False
    # Form-only fields with no model column: preserved for reviewers by
    # appending to why_volunteer below, so nothing a patron typed is lost.
    skills: List[str] = []
    phone: Optional[str] = None
    address: Optional[str] = None

    def to_model_kwargs(self) -> dict:
        # Approval feeds preferred_roles[0] into Volunteer.primary_role_category,
        # a DB enum — translate form labels to canonical slugs, keep valid slugs.
        valid_roles = {category.value for category in VolunteerRoleCategory}
        raw_roles = self.preferred_roles or self.interests
        mapped_roles = list(
            dict.fromkeys(
                role if role in valid_roles else INTEREST_TO_ROLE_CATEGORY.get(role, "other")
                for role in raw_roles
            )
        )
        why = self.why_volunteer.strip()
        extras = []
        if self.skills:
            extras.append("Skills: " + ", ".join(self.skills))
        if self.phone:
            extras.append("Phone: " + self.phone.strip())
        if self.address:
            extras.append("Address: " + self.address.strip())
        if mapped_roles != raw_roles:
            extras.append("Interests: " + ", ".join(raw_roles))
        if extras:
            why = why + "\n\n[From application form]\n" + "\n".join(extras)
        return {
            "why_volunteer": why,
            "background_check_consent": self.background_check_consent,
            "preferred_roles": mapped_roles,
            "preferred_days": self.preferred_days
            or [part.strip() for part in (self.availability or "").split(";") if part.strip()],
            "availability_hours_per_week": self.availability_hours_per_week,
            "previous_volunteer_experience": self.previous_volunteer_experience,
            "volunteer_start_date": self.volunteer_start_date,
            "expected_duration_months": self.expected_duration_months,
            "can_drive": self.can_drive,
            "has_vehicle": self.has_vehicle,
            "references_provided": self.references_provided,
        }


@router.post("/apply", status_code=status.HTTP_201_CREATED)
async def apply_as_volunteer(
    application_data: VolunteerApplyRequest,
    current_user: User = Depends(require_authenticated),
    db: AsyncSession = Depends(get_db),
):
    """Submit a volunteer application."""
    try:
        application = await VolunteerApplicationService.submit_application(
            db=db, user_id=current_user.id, application_data=application_data.to_model_kwargs()
        )
        return {
            "id": application.id,
            "status": application.status,
            "submitted_at": application.submitted_at,
            "message": "Application started. Complete and submit when ready.",
        }
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)) from e


@router.post("/apply/submit/{application_id}")
async def submit_application_for_review(
    application_id: int,
    current_user: User = Depends(require_authenticated),
    db: AsyncSession = Depends(get_db),
):
    """Submit volunteer application for review."""
    try:
        # Verify user owns the application
        result = await db.execute(
            select(VolunteerApplication).where(VolunteerApplication.id == application_id)
        )
        application = result.scalar_one_or_none()
        if not application or application.user_id != current_user.id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN, detail="Not your application"
            )

        application = await VolunteerApplicationService.submit_application_for_review(
            db=db, application_id=application_id
        )
        return {
            "id": application.id,
            "status": application.status,
            "submitted_at": application.submitted_at,
            "message": "Application submitted for review",
        }
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)) from e


@router.get("/me")
async def get_my_volunteer_profile(
    current_user: User = Depends(require_authenticated),
    db: AsyncSession = Depends(get_db),
):
    """Get current user's volunteer profile. Returns 204 No Content if none."""
    volunteer = await _get_current_volunteer(current_user, db)
    if not volunteer:
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    return {
        "id": volunteer.id,
        "name": f"{current_user.first_name or ''} {current_user.last_name or ''}".strip(),
        "status": volunteer.status,
        "primary_role_category": volunteer.primary_role_category,
        "total_hours": volunteer.total_hours,
        "total_shifts": volunteer.total_shifts,
        "last_active_at": volunteer.last_active_at,
        "joined_at": volunteer.approved_at,
        "phone": volunteer.phone,
        "max_hours_per_week": volunteer.max_hours_per_week,
    }


# Keep extracted route groups at the end to preserve FastAPI match order.
router.include_router(me_router)
router.include_router(review_router)
router.include_router(shift_router)
router.include_router(hours_router)
router.include_router(recognition_router)
