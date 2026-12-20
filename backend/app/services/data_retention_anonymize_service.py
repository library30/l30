# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Anonymization of old checkouts, access logs, and reading log entries; inactive account flagging."""

import secrets
from app.core.logging import get_logger
from datetime import datetime, timedelta, timezone
from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from ..models.circulation import Checkout
from ..models.reading import ReadingLogEntry, ReadingRegistration
from ..models.user import RefreshToken, User, UserRole
from ..models.database_subscription import DatabaseAccessLog
from app.services.data_retention_rules_service import (
    ACCESS_LOG_RETENTION_DAYS,
    CHECKOUT_ANONYMIZE_YEARS,
    INACTIVE_ACCOUNT_YEARS,
)

logger = get_logger(__name__)


# checkouts.user_id is NOT NULL with ondelete=RESTRICT by design, so
# anonymization cannot null the column. Instead, aged checkouts are repointed
# at a single inactive system patron (the standard ILS pattern, e.g. Koha's
# AnonymousPatron), which severs the real-patron link while keeping
# circulation rows and their FK invariant intact.
ANONYMIZED_PATRON_EMAIL = "anonymized-patron@system.local"


async def get_or_create_anonymized_patron(db: AsyncSession) -> int:
    result = await db.execute(select(User.id).where(User.email == ANONYMIZED_PATRON_EMAIL))
    anon_id = result.scalar_one_or_none()
    if anon_id is not None:
        return anon_id
    anon = User(
        email=ANONYMIZED_PATRON_EMAIL,
        first_name="Anonymized",
        last_name="Patron",
        # Random token: this account must never be able to log in.
        password_hash=secrets.token_urlsafe(32),
        role=UserRole.PATRON,
        is_active=False,
    )
    db.add(anon)
    await db.flush()
    return anon.id


async def anonymize_old_checkouts(
    db: AsyncSession, *, held_patron_ids: set[int] = frozenset()
) -> int:
    cutoff = datetime.now(timezone.utc) - timedelta(days=CHECKOUT_ANONYMIZE_YEARS * 365)
    anon_id = await get_or_create_anonymized_patron(db)

    conditions = [
        Checkout.user_id != anon_id,
        Checkout.returned_at.isnot(None),
        Checkout.returned_at < cutoff,
    ]
    if held_patron_ids:
        conditions.append(Checkout.user_id.notin_(held_patron_ids))

    result = await db.execute(update(Checkout).where(and_(*conditions)).values(user_id=anon_id))

    anonymized_count = result.rowcount
    if anonymized_count > 0:
        logger.info(f"Anonymized {anonymized_count} old checkout records")

    return anonymized_count


async def _anonymize_minor_checkouts(
    db: AsyncSession,
    *,
    minor_ids: set[int],
    retention_months: int,
    held_patron_ids: set[int] = frozenset(),
) -> int:
    if not minor_ids:
        return 0

    cutoff = datetime.now(timezone.utc) - timedelta(days=retention_months * 30)
    target_ids = minor_ids - held_patron_ids

    if not target_ids:
        return 0

    anon_id = await get_or_create_anonymized_patron(db)
    conditions = [
        Checkout.user_id.in_(target_ids),
        Checkout.returned_at.isnot(None),
        Checkout.returned_at < cutoff,
    ]

    result = await db.execute(update(Checkout).where(and_(*conditions)).values(user_id=anon_id))

    count = result.rowcount
    if count > 0:
        logger.info(
            "Minor (under-18) retention: anonymized %d checkout records (retention=%d months)",
            count,
            retention_months,
        )
    return count


async def anonymize_old_access_logs(
    db: AsyncSession, *, held_patron_ids: set[int] = frozenset()
) -> int:
    cutoff = datetime.now(timezone.utc) - timedelta(days=ACCESS_LOG_RETENTION_DAYS)

    conditions = [
        DatabaseAccessLog.accessed_at < cutoff,
        DatabaseAccessLog.user_id.isnot(None),
    ]
    if held_patron_ids:
        conditions.append(DatabaseAccessLog.user_id.notin_(held_patron_ids))

    result = await db.execute(
        update(DatabaseAccessLog).where(and_(*conditions)).values(user_id=None)
    )

    anonymized_count = result.rowcount
    if anonymized_count > 0:
        logger.info(f"Anonymized {anonymized_count} old database access log records")

    return anonymized_count


async def _anonymize_minor_access_logs(
    db: AsyncSession,
    *,
    minor_ids: set[int],
    retention_months: int,
    held_patron_ids: set[int] = frozenset(),
) -> int:
    if not minor_ids:
        return 0

    cutoff = datetime.now(timezone.utc) - timedelta(days=retention_months * 30)
    target_ids = minor_ids - held_patron_ids

    if not target_ids:
        return 0

    conditions = [
        DatabaseAccessLog.user_id.in_(target_ids),
        DatabaseAccessLog.accessed_at < cutoff,
    ]

    result = await db.execute(
        update(DatabaseAccessLog).where(and_(*conditions)).values(user_id=None)
    )

    count = result.rowcount
    if count > 0:
        logger.info(
            "Minor (under-18) retention: anonymized %d database access log records (retention=%d months)",
            count,
            retention_months,
        )
    return count


async def anonymize_old_reading_log_entries(
    db: AsyncSession, *, held_patron_ids: set[int] = frozenset()
) -> int:
    cutoff = datetime.now(timezone.utc) - timedelta(days=CHECKOUT_ANONYMIZE_YEARS * 365)

    # ReadingLogEntry links to user via ReadingRegistration.
    # Find entry IDs belonging to held patrons so we can exclude them.
    held_entry_ids = set()
    if held_patron_ids:
        held_result = await db.execute(
            select(ReadingLogEntry.id)
            .join(ReadingRegistration, ReadingLogEntry.registration_id == ReadingRegistration.id)
            .where(ReadingRegistration.user_id.in_(held_patron_ids))
        )
        held_entry_ids = {row[0] for row in held_result.all()}

    conditions = [
        ReadingLogEntry.logged_at < cutoff,
        ReadingLogEntry.title.isnot(None),
    ]
    if held_entry_ids:
        conditions.append(ReadingLogEntry.id.notin_(held_entry_ids))

    result = await db.execute(
        update(ReadingLogEntry)
        .where(and_(*conditions))
        .values(title=None, author=None, notes=None, book_cover_url=None)
    )
    anonymized_count = result.rowcount
    held_count = len(held_entry_ids)
    if anonymized_count > 0 or held_count > 0:
        logger.info(
            "Reading log retention: anonymized=%d held=%d (cutoff=%s)",
            anonymized_count,
            held_count,
            cutoff.isoformat(),
        )
    return anonymized_count


async def flag_inactive_accounts(db: AsyncSession) -> int:
    cutoff = datetime.now(timezone.utc) - timedelta(days=INACTIVE_ACCOUNT_YEARS * 365)

    # Find users who haven't logged in (no recent refresh tokens)
    # and haven't had any activity
    inactive_result = await db.execute(
        select(User.id)
        .outerjoin(RefreshToken, RefreshToken.user_id == User.id)
        .outerjoin(Checkout, Checkout.user_id == User.id)
        .where(
            and_(
                User.is_active == True,
                User.deletion_requested_at.is_(None),
                or_(
                    User.updated_at.is_(None),
                    User.updated_at < cutoff,
                ),
            )
        )
        .group_by(User.id)
        .having(
            and_(
                # No recent tokens (max created_at is still old, or no tokens)
                or_(
                    func.count(RefreshToken.id) == 0,
                    func.max(RefreshToken.created_at) < cutoff,
                ),
                # No recent checkouts (max checked_out_at is still old, or no checkouts)
                or_(
                    func.count(Checkout.id) == 0,
                    func.max(Checkout.checked_out_at) < cutoff,
                ),
            )
        )
    )

    inactive_ids = [row[0] for row in inactive_result.all()]

    # For now, just log these - actual archival would need policy decision
    if inactive_ids:
        logger.info(f"Found {len(inactive_ids)} potentially inactive accounts for review")

    return len(inactive_ids)
