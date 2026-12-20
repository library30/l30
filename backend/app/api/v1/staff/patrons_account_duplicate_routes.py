# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Staff patron account routes: duplicate search and merge preview."""

from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, or_, select, and_
from sqlalchemy.ext.asyncio import AsyncSession

from ....core.database import get_db
from ....core.shortcuts import get_or_404
from ....models.circulation import Checkout, Hold
from ....models.favorite import Favorite
from ....models.fine import Fine, FineStatus
from ....models.reading_list import ReadingList
from ....models.user import (
    User,
    UserRole,
    name_blind_hash,
    email_blind_hash,
)
from ..dependencies import require_staff, require_admin
from .patrons_account_schemas import (
    DuplicatePatron,
    DuplicateSearchResponse,
    MergePreview,
    MergeRequest,
)

router = APIRouter()


# =============================================================================
# Duplicate Detection Endpoints
# =============================================================================


@router.get("/{patron_id}/duplicates", response_model=DuplicateSearchResponse)
async def find_duplicate_patrons(
    patron_id: int,
    staff_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """
    Find potential duplicate patron records based on:
    - Exact email match
    - Similar name (first + last)
    - Same phone number
    - Similar library card pattern
    """
    # Get the source patron
    patron = await get_or_404(db, User, patron_id, "Patron not found")

    duplicates = []
    search_criteria = {
        "email": patron.email,
        "name": f"{patron.first_name} {patron.last_name}",
        "phone": patron.phone,
    }

    # Search for duplicates (exclude the source patron)
    query = select(User).where(
        User.id != patron_id,
        User.role == UserRole.PATRON,
    )

    # Build OR conditions for matching
    conditions = []

    # Exact email match (different casing) via blind index (email is encrypted)
    if patron.email:
        conditions.append(User.email_hash == email_blind_hash(patron.email))

    # Same first and last name (names are encrypted; match via blind index)
    conditions.append(
        and_(
            User.first_name_hash == name_blind_hash((patron.first_name or "").strip().lower()),
            User.last_name_hash == name_blind_hash((patron.last_name or "").strip().lower()),
        )
    )

    # Same phone number (if exists)
    if patron.phone:
        # Match by phone last 4 digits (phone is encrypted)
        normalized_phone = "".join(c for c in patron.phone if c.isdigit())
        if len(normalized_phone) >= 4:
            conditions.append(User.phone_last4 == normalized_phone[-4:])

    # Similar name variations (swapped first/last; blind index)
    conditions.append(
        and_(
            User.first_name_hash == name_blind_hash((patron.last_name or "").strip().lower()),
            User.last_name_hash == name_blind_hash((patron.first_name or "").strip().lower()),
        )
    )

    query = query.where(or_(*conditions))

    result = await db.execute(query)
    potential_duplicates = result.scalars().all()

    # Batch fetch statistics for all potential duplicates (avoids N+1 queries)
    dup_ids = [d.id for d in potential_duplicates]
    if dup_ids:
        checkout_result = await db.execute(
            select(Checkout.user_id, func.count(Checkout.id))
            .where(Checkout.user_id.in_(dup_ids))
            .group_by(Checkout.user_id)
        )
        checkout_counts = dict(checkout_result.all())

        hold_result = await db.execute(
            select(Hold.user_id, func.count(Hold.id))
            .where(Hold.user_id.in_(dup_ids))
            .group_by(Hold.user_id)
        )
        hold_counts = dict(hold_result.all())

        fines_result = await db.execute(
            select(Fine.user_id, func.sum(Fine.amount - Fine.amount_paid))
            .where(
                Fine.user_id.in_(dup_ids), Fine.status.in_([FineStatus.unpaid, FineStatus.partial])
            )
            .group_by(Fine.user_id)
        )
        fines_by_user = dict(fines_result.all())
    else:
        checkout_counts = {}
        hold_counts = {}
        fines_by_user = {}

    for dup in potential_duplicates:
        # Determine match type and score
        match_type = "name"
        match_score = 0.0

        if dup.email.lower() == patron.email.lower():
            match_type = "email"
            match_score = 1.0
        elif (
            dup.first_name.lower() == patron.first_name.lower()
            and dup.last_name.lower() == patron.last_name.lower()
        ):
            match_type = "name"
            match_score = 0.9
        elif dup.phone and patron.phone:
            dup_phone = "".join(c for c in dup.phone if c.isdigit())
            src_phone = "".join(c for c in patron.phone if c.isdigit())
            if dup_phone == src_phone:
                match_type = "phone"
                match_score = 0.85
        else:
            match_score = 0.7

        duplicates.append(
            DuplicatePatron(
                id=dup.id,
                email=dup.email,
                first_name=dup.first_name,
                last_name=dup.last_name,
                phone=dup.phone,
                library_card=dup.library_card,
                created_at=dup.created_at,
                is_active=dup.is_active,
                match_type=match_type,
                match_score=match_score,
                total_checkouts=checkout_counts.get(dup.id, 0),
                total_holds=hold_counts.get(dup.id, 0),
                fines_balance=fines_by_user.get(dup.id, Decimal("0.00")),
            )
        )

    # Sort by match score descending
    duplicates.sort(key=lambda x: x.match_score, reverse=True)

    return DuplicateSearchResponse(
        patron_id=patron_id,
        duplicates=duplicates,
        search_criteria=search_criteria,
    )


@router.post("/merge/preview", response_model=MergePreview)
async def preview_patron_merge(
    merge_request: MergeRequest,
    staff_user: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """
    Preview what will happen when merging two patron records.
    Requires admin privileges.
    """
    # Get both patrons
    primary_result = await db.execute(
        select(User).where(User.id == merge_request.primary_patron_id)
    )
    primary = primary_result.scalar_one_or_none()

    secondary_result = await db.execute(
        select(User).where(User.id == merge_request.secondary_patron_id)
    )
    secondary = secondary_result.scalar_one_or_none()

    if not primary or not secondary:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="One or both patrons not found"
        )

    if primary.id == secondary.id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Cannot merge a patron with itself"
        )

    # Count items to transfer
    checkout_count = await db.execute(
        select(func.count(Checkout.id)).where(Checkout.user_id == secondary.id)
    )
    hold_count = await db.execute(select(func.count(Hold.id)).where(Hold.user_id == secondary.id))
    fine_count = await db.execute(select(func.count(Fine.id)).where(Fine.user_id == secondary.id))
    reading_list_count = await db.execute(
        select(func.count(ReadingList.id)).where(ReadingList.user_id == secondary.id)
    )
    favorite_count = await db.execute(
        select(func.count(Favorite.id)).where(Favorite.user_id == secondary.id)
    )

    return MergePreview(
        primary_patron={
            "id": primary.id,
            "email": primary.email,
            "name": f"{primary.first_name} {primary.last_name}",
            "library_card": primary.library_card,
            "created_at": primary.created_at.isoformat(),
        },
        secondary_patron={
            "id": secondary.id,
            "email": secondary.email,
            "name": f"{secondary.first_name} {secondary.last_name}",
            "library_card": secondary.library_card,
            "created_at": secondary.created_at.isoformat(),
        },
        checkouts_to_transfer=checkout_count.scalar() or 0,
        holds_to_transfer=hold_count.scalar() or 0,
        fines_to_transfer=fine_count.scalar() or 0,
        history_records_to_transfer=0,  # Would add reading history count
        reading_lists_to_transfer=reading_list_count.scalar() or 0,
        favorites_to_transfer=favorite_count.scalar() or 0,
    )
