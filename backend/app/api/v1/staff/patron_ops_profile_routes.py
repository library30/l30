# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Staff patron routes: photo, the circulation router, family, active holds, teacher card."""

from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ....core.database import get_db
from ....core.shortcuts import get_or_404
from ....core.rate_limit import limiter
from ....models.user import (
    User,
    UserRole,
)
from ....schemas.user import UserResponse
from ..dependencies import require_staff


from ....models.audit_log import AuditAction, AuditLog
from ....models.outreach import OutreachPartner
from .patrons_schemas import (
    LinkedAccountInfo,
    PatronFamilyResponse,
    PatronPhotoResponse,
    PatronPhotoUpload,
)
from .patron_circulation_routes import router as patron_circulation_router

router = APIRouter()


@router.post("/{patron_id}/photo", response_model=PatronPhotoResponse)
@limiter.limit("10/minute")
async def upload_patron_photo(
    request: Request,
    patron_id: int,
    photo_data: PatronPhotoUpload,
    staff_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """Upload a base64-encoded photo for a patron. Max 5MB."""
    import base64

    patron = await get_or_404(db, User, patron_id, "Patron not found")

    try:
        photo_str = photo_data.photo_data
        if "," in photo_str:
            photo_str = photo_str.split(",")[1]
        decoded = base64.b64decode(photo_str)
        if len(decoded) > 5 * 1024 * 1024:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail="Photo size exceeds 5MB limit"
            )
        if photo_data.content_type not in ["image/jpeg", "image/png", "image/gif", "image/webp"]:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid image format. Supported: JPEG, PNG, GIF, WebP",
            )
        photo_url = f"data:{photo_data.content_type};base64,{photo_str}"
    except HTTPException:
        raise
    except Exception:  # noqa: BLE001  # photo decode — translates to HTTP 400
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid photo data"
        ) from None

    patron.photo_url = photo_url
    await db.commit()
    await db.refresh(patron)

    return PatronPhotoResponse(photo_url=photo_url, message="Photo uploaded successfully")


@router.delete("/{patron_id}/photo", status_code=status.HTTP_204_NO_CONTENT)
@limiter.limit("10/minute")
async def delete_patron_photo(
    request: Request,
    patron_id: int,
    staff_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """Delete a patron's photo."""
    patron = await get_or_404(db, User, patron_id, "Patron not found")
    patron.photo_url = None
    await db.commit()


router.include_router(patron_circulation_router)


@router.get("/{patron_id}/family", response_model=PatronFamilyResponse)
async def get_patron_family(
    patron_id: int,
    staff_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """Get family/linked accounts for a patron."""
    patron = await get_or_404(db, User, patron_id, "Patron not found")

    parent_guardian = None
    if patron.parent_guardian_id:
        parent_result = await db.execute(select(User).where(User.id == patron.parent_guardian_id))
        parent = parent_result.scalar_one_or_none()
        if parent:
            parent_guardian = LinkedAccountInfo(
                id=parent.id,
                first_name=parent.first_name,
                last_name=parent.last_name,
                email=parent.email,
                library_card=parent.library_card,
                is_active=parent.is_active,
            )

    children_result = await db.execute(select(User).where(User.parent_guardian_id == patron_id))
    children_list = children_result.scalars().all()
    children = [
        LinkedAccountInfo(
            id=child.id,
            first_name=child.first_name,
            last_name=child.last_name,
            email=child.email,
            library_card=child.library_card,
            is_active=child.is_active,
        )
        for child in children_list
    ]

    return PatronFamilyResponse(
        patron_id=patron_id,
        parent_guardian=parent_guardian,
        children=children,
    )


# =============================================================================
# Active Holds for Patron (flattened view; backs librarian-agent templates)
# =============================================================================


class PatronActiveHold(BaseModel):
    hold_id: int
    hold_status: str
    queue_position: Optional[int] = None
    hold_created_at: datetime
    hold_notified_at: Optional[datetime] = None
    hold_expires_at: Optional[datetime] = None
    pickup_location_id: Optional[int] = None
    pickup_branch_name: Optional[str] = None
    catalog_item_id: int
    hold_title: str
    hold_author: Optional[str] = None
    hold_item_type: Optional[str] = None
    hold_cover_url: Optional[str] = None


class PatronActiveHoldsResponse(BaseModel):
    patron_id: int
    holds: list[PatronActiveHold]


@router.get(
    "/{patron_id}/active-holds",
    response_model=PatronActiveHoldsResponse,
)
async def list_patron_active_holds(
    patron_id: int,
    staff_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """Active holds (pending or ready) for one patron, flattened with bib title."""
    from sqlalchemy import text

    rows = (
        (
            await db.execute(
                text(
                    "SELECT hold_id, hold_status, queue_position, hold_created_at, "
                    "       hold_notified_at, hold_expires_at, pickup_location_id, "
                    "       pickup_branch_name, catalog_item_id, hold_title, "
                    "       hold_author, hold_item_type, hold_cover_url "
                    "FROM patron_active_holds "
                    "WHERE user_id = :uid "
                    "ORDER BY hold_created_at ASC"
                ),
                {"uid": patron_id},
            )
        )
        .mappings()
        .all()
    )

    holds = [
        PatronActiveHold(
            hold_id=row["hold_id"],
            hold_status=str(row["hold_status"]),
            queue_position=row["queue_position"],
            hold_created_at=row["hold_created_at"],
            hold_notified_at=row["hold_notified_at"],
            hold_expires_at=row["hold_expires_at"],
            pickup_location_id=row["pickup_location_id"],
            pickup_branch_name=row["pickup_branch_name"],
            catalog_item_id=row["catalog_item_id"],
            hold_title=row["hold_title"],
            hold_author=row["hold_author"],
            hold_item_type=row["hold_item_type"],
            hold_cover_url=row["hold_cover_url"],
        )
        for row in rows
    ]
    return PatronActiveHoldsResponse(patron_id=patron_id, holds=holds)


# =============================================================================
# Teacher card management
# =============================================================================


class TeacherCardUpdate(BaseModel):
    school_id: int | None = None


@router.patch("/{patron_id}/teacher-card", response_model=UserResponse)
@limiter.limit("20/minute")
async def update_teacher_card(
    request: Request,
    patron_id: int,
    body: TeacherCardUpdate,
    staff_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """Grant or revoke a patron's teacher card.

    Audited via AuditAction.CHANGE_ROLE.
    """
    patron = await get_or_404(db, User, patron_id, "Patron not found")

    previous_role = patron.role
    previous_school_id = patron.school_id

    if body.school_id is not None:
        school = await db.get(OutreachPartner, body.school_id)
        if school is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="School (outreach partner) not found",
            )
        patron.role = UserRole.TEACHER
        patron.school_id = body.school_id
        action_detail = "grant"
    else:
        patron.role = UserRole.PATRON
        patron.school_id = None
        action_detail = "revoke"

    db.add(
        AuditLog(
            admin_id=staff_user.id,
            target_user_id=patron.id,
            action=AuditAction.CHANGE_ROLE,
            details={
                "feature": "teacher_card",
                "action": action_detail,
                "previous_role": str(previous_role),
                "new_role": str(patron.role),
                "previous_school_id": previous_school_id,
                "new_school_id": patron.school_id,
            },
        )
    )

    await db.commit()
    await db.refresh(patron)
    return patron
