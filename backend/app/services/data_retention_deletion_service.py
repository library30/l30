# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Scheduled account deletion and patron PII scrubbing."""

import secrets
from app.core.logging import get_logger
from datetime import datetime, timedelta, timezone
from typing import Optional
from sqlalchemy import and_, delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from ..core.email import send_deletion_complete_email
from ..models.attendance import AttendanceCheckIn
from ..models.audit_log import AuditAction, AuditLog
from ..models.cipa_compliance import ComputerSession
from ..models.circulation import Checkout, Hold
from ..models.computer import ComputerReservation
from ..models.equipment import EquipmentCheckout
from ..models.event_registration import EventRegistration
from ..models.event_review import EventReview
from ..models.favorite import Favorite
from ..models.fine import Fine
from ..models.reading import ReadingLog, ReadingStats
from ..models.reading_list import ReadingList
from ..models.privacy_ledger import ConsentRecord, DataCorrectionLog, DataSharingLog
from ..models.room import RoomQueue, RoomReservation, RoomWaitlist
from ..models.user import DeletedEmail, PasswordHistory, RefreshToken, User
from app.services.data_retention_rules_service import EMAIL_BLOCK_PERIOD_DAYS, hash_email_for_block

logger = get_logger(__name__)


async def process_scheduled_deletions(
    db: AsyncSession, *, held_patron_ids: set[int] = frozenset()
) -> int:
    now = datetime.now(timezone.utc)

    # Find accounts scheduled for deletion
    result = await db.execute(
        select(User).where(
            and_(
                User.deletion_scheduled_for.isnot(None),
                User.deletion_scheduled_for <= now,
            )
        )
    )
    users_to_delete = result.scalars().all()

    deleted_count = 0

    for user in users_to_delete:
        try:
            # Skip patrons with active litigation holds
            if user.id in held_patron_ids:
                logger.warning(
                    "Skipping deletion of user %d - active litigation hold",
                    user.id,
                )
                continue

            # Check if user still has unpaid fines or active checkouts
            # (They may have accrued during the grace period)
            fines_result = await db.execute(
                select(Fine).where(
                    Fine.user_id == user.id,
                    Fine.amount > Fine.amount_paid,
                )
            )
            if fines_result.scalars().first():
                logger.warning(
                    f"Skipping deletion of user {user.id} - unpaid fines acquired during grace period"
                )
                # Clear the deletion request so staff can review
                user.deletion_requested_at = None
                user.deletion_scheduled_for = None
                continue

            checkouts_result = await db.execute(
                select(Checkout).where(
                    Checkout.user_id == user.id,
                    Checkout.status.in_(["active", "overdue"]),
                )
            )
            if checkouts_result.scalars().first():
                logger.warning(f"Skipping deletion of user {user.id} - active checkouts")
                # Clear the deletion request so staff can review
                user.deletion_requested_at = None
                user.deletion_scheduled_for = None
                continue

            # Store info needed for post-deletion tasks
            user_email = user.email
            user_first_name = user.first_name
            user_role = str(user.role)
            account_age = (now - user.created_at).days if user.created_at else None

            # Record email for 90-day re-registration block
            await _record_deleted_email(
                db=db,
                email=user_email,
                deletion_type="scheduled",
            )

            # Create anonymized audit log entry BEFORE deleting user
            audit_entry = AuditLog(
                admin_id=None,  # System automated
                target_user_id=None,  # Anonymized - don't reference deleted user
                action=AuditAction.GDPR_DELETION_COMPLETED,
                details={
                    "deletion_type": "scheduled_automatic",
                    "user_role": user_role,
                    "account_age_days": account_age,
                    "grace_period_completed": True,
                },
                ip_address=None,
                user_agent="DataRetentionService/1.0",
            )
            db.add(audit_entry)

            # Perform deletion
            await _delete_user_data(db, user.id)

            deleted_count += 1
            logger.info(f"Processed scheduled deletion for user {user.id}")

            # Send final confirmation email (best effort, after commit)
            try:
                await send_deletion_complete_email(user_email, user_first_name)
            except Exception as email_error:  # noqa: BLE001 - best-effort post-deletion email; failure must not undo the completed deletion
                logger.warning(f"Failed to send deletion confirmation email: {email_error}")

        except Exception as e:  # noqa: BLE001 - per-iteration boundary: one user's deletion failure must not crash the batch over all users
            logger.error(f"Error processing deletion for user {user.id}: {e}")
            continue

    return deleted_count


async def _record_deleted_email(
    db: AsyncSession,
    email: str,
    deletion_type: str,
    staff_id: Optional[int] = None,
) -> None:
    email_hash = hash_email_for_block(email)
    now = datetime.now(timezone.utc)

    # Check if already exists
    result = await db.execute(select(DeletedEmail).where(DeletedEmail.email_hash == email_hash))
    existing = result.scalar_one_or_none()

    if existing:
        # Update expiry
        existing.block_expires_at = now + timedelta(days=EMAIL_BLOCK_PERIOD_DAYS)
        existing.deleted_at = now
        existing.deletion_type = deletion_type
        existing.processed_by_staff_id = staff_id
    else:
        # Create new record
        deleted_email = DeletedEmail(
            email_hash=email_hash,
            deleted_at=now,
            block_expires_at=now + timedelta(days=EMAIL_BLOCK_PERIOD_DAYS),
            deletion_type=deletion_type,
            processed_by_staff_id=staff_id,
        )
        db.add(deleted_email)


def scrub_user_pii(user: User, *, now: datetime) -> None:
    """Tombstone a user row in place: clear every PII column but keep the row
    so NOT NULL / RESTRICT circulation FKs stay intact. Blind-index hashes
    (email/name/phone) and the under-18 flag recompute automatically on flush
    via the User event listeners. Shared by the GDPR deletion path
    (api/v1/privacy/helpers.py) and retention deletion below.
    """
    user.email = f"deleted-{user.id}@deleted.local"
    user.set_name("Deleted", "User")
    user.set_phone(None)
    user.address = None
    user.address_line1 = None
    user.address_line2 = None
    user.city = None
    user.state = None
    user.zip_code = None
    user.date_of_birth = None
    user.emergency_contact_name = None
    user.emergency_contact_phone = None
    user.pronouns = None
    user.accessibility_needs = None
    user.photo_url = None
    user.custom_fields = None
    user.parental_consent_email = None
    user.recovery_email = None
    user.estate_contact_name = None
    user.estate_contact_email = None
    user.estate_contact_phone = None
    user.estate_followup_notes = None
    # Random token so the hash can never match a legitimate password.
    user.password_hash = secrets.token_urlsafe(32)
    user.is_active = False
    user.deletion_requested_at = now


async def _delete_user_data(db: AsyncSession, user_id: int) -> None:
    # Look up the user's email so we can clean up tables keyed on patron_email
    # rather than user_id (events, reviews use email-only identifiers).
    email_result = await db.execute(select(User.email).where(User.id == user_id))
    user_email = email_result.scalar_one_or_none()

    # Delete tokens and history
    await db.execute(delete(RefreshToken).where(RefreshToken.user_id == user_id))
    await db.execute(delete(PasswordHistory).where(PasswordHistory.user_id == user_id))

    # Cancel and delete holds
    await db.execute(update(Hold).where(Hold.user_id == user_id).values(status="cancelled"))
    await db.execute(delete(Hold).where(Hold.user_id == user_id))

    # Delete user content
    await db.execute(delete(Favorite).where(Favorite.user_id == user_id))
    await db.execute(delete(ReadingList).where(ReadingList.user_id == user_id))
    await db.execute(delete(ReadingLog).where(ReadingLog.user_id == user_id))
    await db.execute(delete(ReadingStats).where(ReadingStats.user_id == user_id))

    # Event registrations and reviews are keyed on patron_email (no user_id column).
    # Use a case-insensitive match so capitalization differences don't leave PII behind.
    if user_email:
        normalized_email = user_email.lower()
        await db.execute(
            delete(EventRegistration).where(
                func.lower(EventRegistration.patron_email) == normalized_email
            )
        )
        await db.execute(
            delete(EventReview).where(func.lower(EventReview.patron_email) == normalized_email)
        )

    # Delete room-related records — these lose meaning without the patron.
    await db.execute(delete(RoomWaitlist).where(RoomWaitlist.patron_id == user_id))
    await db.execute(delete(RoomQueue).where(RoomQueue.patron_id == user_id))
    # Room reservations: anonymize so historical room usage stats stay intact,
    # but strip the patron_id and any contact PII captured for the booking.
    await db.execute(
        update(RoomReservation)
        .where(RoomReservation.patron_id == user_id)
        .values(
            patron_id=None,
            contact_name=None,
            contact_email=None,
            contact_phone=None,
        )
    )

    # Equipment checkouts — delete patron-linked records (FK is SET NULL but the
    # row contains personal lending history, so remove it entirely).
    await db.execute(delete(EquipmentCheckout).where(EquipmentCheckout.user_id == user_id))

    # Anonymize attendance check-ins so program/event attendance counts remain
    # accurate without retaining patron identifiers or guest contact details.
    await db.execute(
        update(AttendanceCheckIn)
        .where(AttendanceCheckIn.patron_id == user_id)
        .values(patron_id=None, guest_name=None, guest_email=None, guest_phone=None)
    )

    # Anonymize computer reservations and sessions (kept for usage stats /
    # CIPA reporting, but strip patron link and guest PII).
    await db.execute(
        update(ComputerReservation)
        .where(ComputerReservation.patron_id == user_id)
        .values(
            patron_id=None,
            guest_name=None,
            guest_email=None,
            guest_phone=None,
        )
    )
    await db.execute(
        update(ComputerSession).where(ComputerSession.patron_id == user_id).values(patron_id=None)
    )

    # Checkout history: KEEP user_id pointing at the soft-deleted row below.
    # checkouts.user_id is NOT NULL with ondelete=RESTRICT by design (never
    # orphan circulation records); the PII-scrubbed tombstone severs the
    # identity link. Setting user_id=None here raised NotNullViolation and
    # rolled back retention deletion for any patron with checkout history
    # (same bug class as the GDPR deletion path, fixed the same way).
    await db.execute(update(Fine).where(Fine.user_id == user_id).values(user_id=None))

    # Anonymize audit logs (keep the log but remove user reference)
    await db.execute(
        update(AuditLog).where(AuditLog.target_user_id == user_id).values(target_user_id=None)
    )
    await db.execute(update(AuditLog).where(AuditLog.admin_id == user_id).values(admin_id=None))

    # Anonymize privacy ledger records (keep for compliance, remove user link)
    await db.execute(
        update(ConsentRecord).where(ConsentRecord.user_id == user_id).values(user_id=None)
    )
    await db.execute(
        update(DataSharingLog).where(DataSharingLog.user_id == user_id).values(user_id=None)
    )
    await db.execute(
        update(DataCorrectionLog).where(DataCorrectionLog.user_id == user_id).values(user_id=None)
    )

    # Soft-delete the user record: scrub PII but keep the row so NOT NULL /
    # RESTRICT circulation FKs stay intact (mirrors the GDPR deletion path).
    # A hard delete(User) raised ForeignKeyViolation for any patron with
    # checkout history.
    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if user:
        scrub_user_pii(user, now=datetime.now(timezone.utc))
