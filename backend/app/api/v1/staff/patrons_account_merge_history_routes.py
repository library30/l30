# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Staff patron account routes: merge history and merge audit."""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ....core.database import get_db
from ....core.shortcuts import get_or_404
from ....models.patron_merge_audit import PatronMergeAudit
from ....models.user import (
    User,
)
from ..dependencies import require_staff, require_admin
from .patrons_account_schemas import (
    MergeHistoryResponse,
    PatronMergeAuditLogResponse,
)

router = APIRouter()


@router.get("/{patron_id}/merge-history", response_model=MergeHistoryResponse)
async def get_patron_merge_history(
    patron_id: int,
    staff_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """
    Get the merge history for a patron.

    Returns all merges where this patron was either:
    - The primary patron (received data from another patron)
    - The secondary patron (was merged into another patron and deleted)

    Note: If a patron was merged as secondary, their ID will no longer exist
    in the users table, but the merge history is preserved.
    """
    # Check if patron exists (for primary patron queries)
    result = await db.execute(select(User).where(User.id == patron_id))
    patron = result.scalar_one_or_none()

    # Get merges where this patron was the primary (kept) patron
    as_primary_result = await db.execute(
        select(PatronMergeAudit)
        .where(PatronMergeAudit.primary_patron_id == patron_id)
        .order_by(PatronMergeAudit.merged_at.desc())
    )
    merges_as_primary = as_primary_result.scalars().all()

    # Get merges where this patron was the secondary (deleted) patron
    as_secondary_result = await db.execute(
        select(PatronMergeAudit)
        .where(PatronMergeAudit.secondary_patron_id == patron_id)
        .order_by(PatronMergeAudit.merged_at.desc())
    )
    merges_as_secondary = as_secondary_result.scalars().all()

    # If no patron exists and no merge history, return 404
    if not patron and not merges_as_primary and not merges_as_secondary:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Patron not found and no merge history exists",
        )

    # Batch fetch all staff users referenced in merge audits (avoids N+1 queries)
    all_merges = list(merges_as_primary) + list(merges_as_secondary)
    staff_ids = {m.merged_by_id for m in all_merges if m.merged_by_id}
    staff_by_id = {}
    if staff_ids:
        staff_result = await db.execute(select(User).where(User.id.in_(staff_ids)))
        staff_by_id = {u.id: u for u in staff_result.scalars().all()}

    # Convert to response format
    def audit_to_response(audit: PatronMergeAudit) -> PatronMergeAuditLogResponse:
        # Get merged_by user name from pre-fetched data
        merged_by_name = None
        if audit.merged_by_id and audit.merged_by_id in staff_by_id:
            staff = staff_by_id[audit.merged_by_id]
            merged_by_name = f"{staff.first_name} {staff.last_name}"

        # Extract deleted patron info from archived data
        deleted_patron_email = None
        deleted_patron_name = None
        if audit.data_archived and "user" in audit.data_archived:
            user_data = audit.data_archived["user"]
            deleted_patron_email = user_data.get("email")
            first_name = user_data.get("first_name", "")
            last_name = user_data.get("last_name", "")
            deleted_patron_name = f"{first_name} {last_name}".strip() or None

        return PatronMergeAuditLogResponse(
            id=audit.id,
            merged_at=audit.merged_at,
            merged_by_id=audit.merged_by_id,
            merged_by_name=merged_by_name,
            primary_patron_id=audit.primary_patron_id,
            secondary_patron_id=audit.secondary_patron_id,
            deleted_patron_email=deleted_patron_email,
            deleted_patron_name=deleted_patron_name,
            checkouts_transferred=audit.checkouts_transferred,
            holds_transferred=audit.holds_transferred,
            fines_transferred=audit.fines_transferred,
            reading_lists_transferred=audit.reading_lists_transferred,
            favorites_transferred=audit.favorites_transferred,
            total_items_transferred=audit.total_items_transferred,
            has_archived_data=audit.data_archived is not None,
        )

    as_primary_responses = [audit_to_response(m) for m in merges_as_primary]
    as_secondary_responses = [audit_to_response(m) for m in merges_as_secondary]

    return MergeHistoryResponse(
        patron_id=patron_id,
        as_primary=as_primary_responses,
        as_secondary=as_secondary_responses,
        total_merges=len(merges_as_primary) + len(merges_as_secondary),
    )


@router.get("/merge-audit/{audit_id}")
async def get_merge_audit_details(
    audit_id: int,
    staff_user: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """
    Get the full details of a specific merge audit record.

    Requires admin privileges. Returns the complete archived data
    for potential data recovery purposes.
    """
    audit = await get_or_404(db, PatronMergeAudit, audit_id, "Merge audit record not found")

    # Get merged_by user info
    merged_by_info = None
    if audit.merged_by_id:
        staff_result = await db.execute(select(User).where(User.id == audit.merged_by_id))
        merged_by = staff_result.scalar_one_or_none()
        if merged_by:
            merged_by_info = {
                "id": merged_by.id,
                "name": f"{merged_by.first_name} {merged_by.last_name}",
                "email": merged_by.email,
            }

    # Get primary patron info if they still exist
    primary_patron_info = None
    if audit.primary_patron_id:
        primary_result = await db.execute(select(User).where(User.id == audit.primary_patron_id))
        primary = primary_result.scalar_one_or_none()
        if primary:
            primary_patron_info = {
                "id": primary.id,
                "name": f"{primary.first_name} {primary.last_name}",
                "email": primary.email,
                "library_card": primary.library_card,
            }

    return {
        "id": audit.id,
        "merged_at": audit.merged_at,
        "merged_by": merged_by_info,
        "primary_patron": primary_patron_info,
        "primary_patron_id": audit.primary_patron_id,
        "secondary_patron_id": audit.secondary_patron_id,
        "data_transferred": audit.data_transferred,
        "data_archived": audit.data_archived,
        "checkouts_transferred": audit.checkouts_transferred,
        "holds_transferred": audit.holds_transferred,
        "fines_transferred": audit.fines_transferred,
        "reading_lists_transferred": audit.reading_lists_transferred,
        "favorites_transferred": audit.favorites_transferred,
        "total_items_transferred": audit.total_items_transferred,
        "notes": audit.notes,
        "ip_address": audit.ip_address,
        "created_at": audit.created_at,
    }
