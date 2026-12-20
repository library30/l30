# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Staff patron account routes: patron merge."""

from app.core.logging import get_logger
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from ....core.database import get_db
from ....core.rate_limit import limiter
from ....models.audit_log import AuditAction, AuditLog
from ....models.circulation import Checkout, Hold
from ....models.favorite import Favorite
from ....models.fine import Fine
from ....models.notification import NotificationPreferences
from ....models.patron_merge_audit import PatronMergeAudit
from ....models.patron_communication import PatronNote
from ....models.reading_list import ReadingList
from ....models.user import (
    User,
    UserRole,
    PatronStatus,
)
from ..dependencies import require_admin
from .patrons_account_schemas import (
    MergeRequest,
    MergeResponse,
)

logger = get_logger(__name__)

router = APIRouter()


@router.post("/merge", response_model=MergeResponse)
@limiter.limit("5/minute")
async def merge_patron_records(
    request: Request,
    merge_request: MergeRequest,
    staff_user: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """
    Merge two patron records. The secondary patron's data is transferred
    to the primary patron, then the secondary patron is deleted.

    Creates a complete audit trail including:
    - Snapshot of secondary patron's data before deletion
    - Details of all data transferred
    - Counts of items transferred

    Requires admin privileges. Data can be recovered from audit log if needed.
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

    if primary.role != UserRole.PATRON or secondary.role != UserRole.PATRON:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Can only merge patron accounts"
        )

    # =========================================================================
    # Step 1: Archive secondary patron's data BEFORE any modifications
    # =========================================================================

    # Get notification preferences for archiving
    prefs_result = await db.execute(
        select(NotificationPreferences).where(NotificationPreferences.user_id == secondary.id)
    )
    notification_prefs = prefs_result.scalar_one_or_none()

    # Archive secondary patron's user data
    archived_user_data = {
        "id": secondary.id,
        "email": secondary.email,
        "first_name": secondary.first_name,
        "last_name": secondary.last_name,
        "phone": secondary.phone,
        "address": secondary.address,
        "library_card": secondary.library_card,
        "is_active": secondary.is_active,
        "role": str(secondary.role) if secondary.role else None,
        "created_at": secondary.created_at.isoformat() if secondary.created_at else None,
        "notification_preferences": {
            "email_enabled": notification_prefs.email_enabled if notification_prefs else True,
            "sms_enabled": notification_prefs.sms_enabled if notification_prefs else False,
        }
        if notification_prefs
        else None,
    }

    # Collect data to transfer and archive
    data_transferred = {
        "checkouts": [],
        "holds": [],
        "fines": [],
        "reading_lists": [],
        "favorites": [],
        "notes": [],
    }

    data_archived = {
        "user": archived_user_data,
        "checkouts": [],
        "holds": [],
        "fines": [],
        "reading_lists": [],
        "favorites": [],
        "notes": [],
    }

    # =========================================================================
    # Step 2: Transfer checkouts (with archiving)
    # =========================================================================
    checkouts_transferred = 0
    result = await db.execute(select(Checkout).where(Checkout.user_id == secondary.id))
    checkouts = result.scalars().all()
    for checkout in checkouts:
        checkout_data = {
            "id": checkout.id,
            "item_id": checkout.item_id,
            "status": str(checkout.status) if checkout.status else None,
            "checked_out_at": checkout.checked_out_at.isoformat()
            if checkout.checked_out_at
            else None,
            "due_date": checkout.due_date.isoformat() if checkout.due_date else None,
        }
        data_archived["checkouts"].append(checkout_data)

        if merge_request.merge_checkouts:
            checkout.user_id = primary.id
            data_transferred["checkouts"].append(checkout_data)
            checkouts_transferred += 1

    # =========================================================================
    # Step 3: Transfer holds (with archiving)
    # =========================================================================
    holds_transferred = 0
    result = await db.execute(select(Hold).where(Hold.user_id == secondary.id))
    holds = result.scalars().all()
    for hold in holds:
        hold_data = {
            "id": hold.id,
            "item_id": hold.item_id,
            "status": str(hold.status) if hold.status else None,
            "position": hold.position,
            "created_at": hold.created_at.isoformat() if hold.created_at else None,
        }
        data_archived["holds"].append(hold_data)

        if merge_request.merge_holds:
            hold.user_id = primary.id
            data_transferred["holds"].append(hold_data)
            holds_transferred += 1

    # =========================================================================
    # Step 4: Transfer fines (with archiving)
    # =========================================================================
    fines_transferred = 0
    result = await db.execute(select(Fine).where(Fine.user_id == secondary.id))
    fines = result.scalars().all()
    for fine in fines:
        fine_data = {
            "id": fine.id,
            "fine_type": str(fine.fine_type) if fine.fine_type else None,
            "amount": str(fine.amount) if fine.amount else "0.00",
            "amount_paid": str(fine.amount_paid) if fine.amount_paid else "0.00",
            "status": str(fine.status) if fine.status else None,
            "description": fine.description,
            "created_at": fine.created_at.isoformat() if fine.created_at else None,
        }
        data_archived["fines"].append(fine_data)

        if merge_request.merge_fines:
            fine.user_id = primary.id
            data_transferred["fines"].append(fine_data)
            fines_transferred += 1

    # =========================================================================
    # Step 5: Transfer reading lists (with archiving) - TRANSFER instead of delete
    # =========================================================================
    reading_lists_transferred = 0
    result = await db.execute(
        select(ReadingList)
        .where(ReadingList.user_id == secondary.id)
        .options(selectinload(ReadingList.items))
    )
    reading_lists = result.scalars().all()
    for reading_list in reading_lists:
        list_data = {
            "id": reading_list.id,
            "name": reading_list.name,
            "description": reading_list.description,
            "created_at": reading_list.created_at.isoformat() if reading_list.created_at else None,
            "items": [
                {
                    "id": item.id,
                    "catalog_item_id": item.catalog_item_id,
                    "added_at": item.added_at.isoformat() if item.added_at else None,
                }
                for item in reading_list.items
            ],
        }
        data_archived["reading_lists"].append(list_data)

        if merge_request.merge_reading_lists:
            # Transfer the reading list to primary patron
            reading_list.user_id = primary.id
            # Append "(merged)" to name to indicate it came from a merge
            reading_list.name = f"{reading_list.name} (merged)"
            data_transferred["reading_lists"].append(list_data)
            reading_lists_transferred += 1

    # =========================================================================
    # Step 6: Transfer favorites (with archiving) - TRANSFER instead of delete
    # =========================================================================
    favorites_transferred = 0
    result = await db.execute(select(Favorite).where(Favorite.user_id == secondary.id))
    favorites = result.scalars().all()

    # Get existing favorites for primary patron to avoid duplicates
    primary_favorites_result = await db.execute(
        select(Favorite.catalog_item_id).where(Favorite.user_id == primary.id)
    )
    primary_favorite_item_ids = set(primary_favorites_result.scalars().all())

    for favorite in favorites:
        favorite_data = {
            "id": favorite.id,
            "catalog_item_id": favorite.catalog_item_id,
            "created_at": favorite.created_at.isoformat() if favorite.created_at else None,
        }
        data_archived["favorites"].append(favorite_data)

        if merge_request.merge_favorites:
            # Only transfer if primary doesn't already have this favorite
            if favorite.catalog_item_id not in primary_favorite_item_ids:
                favorite.user_id = primary.id
                data_transferred["favorites"].append(favorite_data)
                favorites_transferred += 1
                primary_favorite_item_ids.add(favorite.catalog_item_id)
            else:
                # Delete duplicate favorite (will be deleted with patron anyway)
                await db.delete(favorite)

    # =========================================================================
    # Step 6a: Carry over the more restrictive patron status
    #
    # A merge must never RELAX a restriction. Without this, merging a BLOCKED
    # duplicate into an ACTIVE primary left the survivor ACTIVE and deleted the
    # blocked record -- i.e. "merge the duplicate" silently cleared the block.
    # =========================================================================
    _STATUS_SEVERITY = {
        PatronStatus.ACTIVE: 0,
        PatronStatus.SUSPENDED: 1,
        PatronStatus.BLOCKED: 2,
        PatronStatus.DECEASED: 3,
    }
    # A status missing from that table must not default to 0, which ranks it as
    # permissive as ACTIVE and lets the merge drop it -- the same silent relaxing
    # this block exists to prevent. Rank an unmapped status above everything known,
    # so a PatronStatus added later is carried over until someone ranks it.
    _UNMAPPED_SEVERITY = max(_STATUS_SEVERITY.values()) + 1
    # User.patron_status is a legacy `Column(SQLEnum(PatronStatus))`, so mypy reads
    # it as Column[Any] rather than PatronStatus and rejects the dict lookup. The
    # value is a real PatronStatus at runtime; the ignores go when the model moves
    # to Mapped[].
    primary_severity = _STATUS_SEVERITY.get(primary.patron_status, _UNMAPPED_SEVERITY)  # type: ignore[call-overload]
    secondary_severity = _STATUS_SEVERITY.get(secondary.patron_status, _UNMAPPED_SEVERITY)  # type: ignore[call-overload]
    if secondary_severity > primary_severity:
        primary.patron_status = secondary.patron_status
        # A restriction with no reason attached is not auditable, so carry the
        # secondary's justification across with the status it belongs to.
        primary.suspension_reason = secondary.suspension_reason
        primary.suspended_until = secondary.suspended_until

    # =========================================================================
    # Step 6b: Transfer staff notes (with archiving)
    #
    # PatronNote.patron_id is NOT NULL with a `patron` backref, so leaving these
    # attached to the secondary and then deleting it makes SQLAlchemy try to
    # nullify the FK -> NotNullViolationError. Merging duplicate patrons is
    # precisely when notes exist, so this 500'd the common case.
    # =========================================================================
    notes_transferred = 0
    result = await db.execute(select(PatronNote).where(PatronNote.patron_id == secondary.id))
    for note in result.scalars().all():
        note_data = {
            "id": note.id,
            "created_at": note.created_at.isoformat() if note.created_at else None,
        }
        data_archived["notes"].append(note_data)
        note.patron_id = primary.id
        data_transferred["notes"].append(note_data)
        notes_transferred += 1

    # =========================================================================
    # Step 7: Create audit record BEFORE deleting secondary patron
    # =========================================================================

    # Get IP address and user agent for security tracking
    ip_address = request.client.host if request.client else None
    user_agent = request.headers.get("user-agent")

    # Create the merge audit record
    merge_audit = PatronMergeAudit(
        primary_patron_id=primary.id,
        secondary_patron_id=secondary.id,
        merged_by_id=staff_user.id,
        merged_at=datetime.now(timezone.utc),
        data_transferred=data_transferred,
        data_archived=data_archived,
        checkouts_transferred=checkouts_transferred,
        holds_transferred=holds_transferred,
        fines_transferred=fines_transferred,
        reading_lists_transferred=reading_lists_transferred,
        favorites_transferred=favorites_transferred,
        ip_address=ip_address,
        user_agent=user_agent[:500] if user_agent and len(user_agent) > 500 else user_agent,
    )
    db.add(merge_audit)

    # Also create a general audit log entry for the PATRON_MERGE action
    audit_log = AuditLog(
        admin_id=staff_user.id,
        target_user_id=primary.id,
        action=AuditAction.PATRON_MERGE,
        details={
            "primary_patron_id": primary.id,
            "secondary_patron_id": secondary.id,
            "secondary_patron_email": secondary.email,
            "secondary_patron_name": f"{secondary.first_name} {secondary.last_name}",
            "checkouts_transferred": checkouts_transferred,
            "holds_transferred": holds_transferred,
            "fines_transferred": fines_transferred,
            "reading_lists_transferred": reading_lists_transferred,
            "favorites_transferred": favorites_transferred,
            "notes_transferred": notes_transferred,
            "patron_status_after_merge": str(primary.patron_status),
        },
        ip_address=ip_address,
        user_agent=user_agent[:500] if user_agent and len(user_agent) > 500 else user_agent,
    )
    db.add(audit_log)

    # Flush to get the audit record ID before deleting the patron
    await db.flush()
    audit_log_id = merge_audit.id

    # =========================================================================
    # Step 8: Delete the secondary patron
    # =========================================================================
    await db.delete(secondary)

    await db.commit()

    logger.info(
        f"Merged patron {secondary.id} into {primary.id} by admin {staff_user.id}",
        extra={
            "primary_id": primary.id,
            "secondary_id": secondary.id,
            "admin_id": staff_user.id,
            "audit_log_id": audit_log_id,
            "checkouts": checkouts_transferred,
            "holds": holds_transferred,
            "fines": fines_transferred,
            "reading_lists": reading_lists_transferred,
            "favorites": favorites_transferred,
        },
    )

    return MergeResponse(
        message="Patron records merged successfully",
        merged_patron_id=primary.id,
        deleted_patron_id=secondary.id,
        checkouts_transferred=checkouts_transferred,
        holds_transferred=holds_transferred,
        fines_transferred=fines_transferred,
        history_transferred=notes_transferred,
        reading_lists_transferred=reading_lists_transferred,
        favorites_transferred=favorites_transferred,
        audit_log_id=audit_log_id,
    )
