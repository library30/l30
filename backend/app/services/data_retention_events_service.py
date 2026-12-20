# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Anonymization of old event registrations and attendance records."""

from app.core.logging import get_logger
from datetime import datetime, timedelta, timezone
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from ..core.config import get_settings
from ..models.attendance import AttendanceCheckIn, AttendanceSession
from ..models.event import Event
from ..models.event_registration import EventRegistration
from ..models.user import User

logger = get_logger(__name__)


# Marker used to make event-registration / attendance-checkin anonymization
# idempotent across runs. Any row whose email matches this domain is skipped.
ANONYMIZED_EMAIL_DOMAIN = "@anonymized.invalid"
ANONYMIZED_NAME_PLACEHOLDER = "[anonymized]"
_RETENTION_BATCH_SIZE = 1000


async def anonymize_old_event_registrations(
    db: AsyncSession, *, held_patron_ids: set[int] = frozenset()
) -> dict:
    cfg = get_settings()
    cutoff = datetime.now(timezone.utc) - timedelta(days=cfg.event_registration_retention_days)

    # Look up emails for patrons under litigation hold so we can exclude
    # their event registrations (which are keyed on patron_email, not user_id).
    held_emails: set[str] = set()
    if held_patron_ids:
        email_result = await db.execute(select(User.email).where(User.id.in_(held_patron_ids)))
        held_emails = {row[0].lower() for row in email_result.all() if row[0]}

    # Use end_time when available, otherwise fall back to start_time.
    event_time = func.coalesce(Event.end_time, Event.start_time)

    # Candidate rows: joined to events whose effective time is past cutoff.
    base_select = (
        select(EventRegistration.id, EventRegistration.patron_email)
        .join(Event, EventRegistration.event_id == Event.id)
        .where(event_time < cutoff)
    )

    result = await db.execute(base_select)
    rows = result.all()

    anonymized = 0
    deleted = 0
    skipped = 0
    held = 0

    if cfg.retention_anonymize_instead_of_delete:
        # Process in batches to keep transactions reasonably sized.
        to_anonymize: list[int] = []
        for reg_id, email in rows:
            if email and email.endswith(ANONYMIZED_EMAIL_DOMAIN):
                skipped += 1
                continue
            if email and email.lower() in held_emails:
                held += 1
                continue
            to_anonymize.append(reg_id)

        for i in range(0, len(to_anonymize), _RETENTION_BATCH_SIZE):
            chunk = to_anonymize[i : i + _RETENTION_BATCH_SIZE]
            # Per-row update so the email placeholder embeds the row id.
            for reg_id in chunk:
                await db.execute(
                    update(EventRegistration)
                    .where(EventRegistration.id == reg_id)
                    .values(
                        patron_name=ANONYMIZED_NAME_PLACEHOLDER,
                        patron_email=f"anon-{reg_id}{ANONYMIZED_EMAIL_DOMAIN}",
                        patron_phone=None,
                    )
                )
                anonymized += 1
            await db.flush()
    else:
        ids = [reg_id for reg_id, email in rows if not (email and email.lower() in held_emails)]
        for i in range(0, len(ids), _RETENTION_BATCH_SIZE):
            chunk = ids[i : i + _RETENTION_BATCH_SIZE]
            res = await db.execute(delete(EventRegistration).where(EventRegistration.id.in_(chunk)))
            deleted += res.rowcount or 0
            await db.flush()
        held = len(rows) - len(ids)

    if held:
        logger.warning(
            "Event-registration retention: %d record(s) skipped due to litigation hold",
            held,
        )
    summary = {
        "anonymized": anonymized,
        "deleted": deleted,
        "skipped_already_anonymized": skipped,
        "skipped_litigation_hold": held,
    }
    if anonymized or deleted:
        logger.info(
            "Event-registration retention: anonymized=%d deleted=%d skipped=%d (cutoff=%s)",
            anonymized,
            deleted,
            skipped,
            cutoff.isoformat(),
        )
    return summary


async def anonymize_old_attendance_records(
    db: AsyncSession, *, held_patron_ids: set[int] = frozenset()
) -> dict:
    cfg = get_settings()
    cutoff_date = (
        datetime.now(timezone.utc) - timedelta(days=cfg.attendance_record_retention_days)
    ).date()

    base_select = (
        select(
            AttendanceCheckIn.id,
            AttendanceCheckIn.guest_email,
            AttendanceCheckIn.patron_id,
        )
        .join(AttendanceSession, AttendanceCheckIn.session_id == AttendanceSession.id)
        .where(AttendanceSession.session_date < cutoff_date)
    )

    result = await db.execute(base_select)
    rows = result.all()

    anonymized = 0
    deleted = 0
    skipped = 0
    held = 0

    if cfg.retention_anonymize_instead_of_delete:
        to_anonymize: list[int] = []
        for ci_id, email, patron_id in rows:
            # guest_email is nullable here, so a row with NULL email can't be
            # marked already-anonymized via the email domain. We use the
            # marker only when an email is present -- if guest_email is NULL
            # AND guest_name/library_card_number/phone are also empty we
            # still re-issue the update (cheap, idempotent in effect).
            if email and email.endswith(ANONYMIZED_EMAIL_DOMAIN):
                skipped += 1
                continue
            if patron_id and patron_id in held_patron_ids:
                held += 1
                continue
            to_anonymize.append(ci_id)

        for i in range(0, len(to_anonymize), _RETENTION_BATCH_SIZE):
            chunk = to_anonymize[i : i + _RETENTION_BATCH_SIZE]
            for ci_id in chunk:
                await db.execute(
                    update(AttendanceCheckIn)
                    .where(AttendanceCheckIn.id == ci_id)
                    .values(
                        guest_name=None,
                        guest_email=f"anon-{ci_id}{ANONYMIZED_EMAIL_DOMAIN}",
                        guest_phone=None,
                        library_card_number=None,
                    )
                )
                anonymized += 1
            await db.flush()
    else:
        ids = []
        for ci_id, email, patron_id in rows:
            if patron_id and patron_id in held_patron_ids:
                held += 1
                continue
            ids.append(ci_id)
        for i in range(0, len(ids), _RETENTION_BATCH_SIZE):
            chunk = ids[i : i + _RETENTION_BATCH_SIZE]
            res = await db.execute(delete(AttendanceCheckIn).where(AttendanceCheckIn.id.in_(chunk)))
            deleted += res.rowcount or 0
            await db.flush()

    if held:
        logger.warning(
            "Attendance retention: %d record(s) skipped due to litigation hold",
            held,
        )
    summary = {
        "anonymized": anonymized,
        "deleted": deleted,
        "skipped_already_anonymized": skipped,
        "skipped_litigation_hold": held,
    }
    if anonymized or deleted:
        logger.info(
            "Attendance retention: anonymized=%d deleted=%d skipped=%d (cutoff=%s)",
            anonymized,
            deleted,
            skipped,
            cutoff_date.isoformat(),
        )
    return summary


async def _anonymize_minor_event_registrations(
    db: AsyncSession,
    *,
    minor_emails: set[str],
    retention_months: int,
    held_patron_ids: set[int] = frozenset(),
) -> int:
    if not minor_emails:
        return 0

    cutoff = datetime.now(timezone.utc) - timedelta(days=retention_months * 30)
    event_time = func.coalesce(Event.end_time, Event.start_time)

    # Look up emails under litigation hold to exclude
    held_emails: set[str] = set()
    if held_patron_ids:
        email_result = await db.execute(select(User.email).where(User.id.in_(held_patron_ids)))
        held_emails = {row[0].lower() for row in email_result.all() if row[0]}

    target_emails = minor_emails - held_emails

    if not target_emails:
        return 0

    base_select = (
        select(EventRegistration.id, EventRegistration.patron_email)
        .join(Event, EventRegistration.event_id == Event.id)
        .where(
            event_time < cutoff,
            func.lower(EventRegistration.patron_email).in_(target_emails),
        )
    )

    result = await db.execute(base_select)
    rows = result.all()

    anonymized = 0
    for reg_id, email in rows:
        if email and email.endswith(ANONYMIZED_EMAIL_DOMAIN):
            continue
        await db.execute(
            update(EventRegistration)
            .where(EventRegistration.id == reg_id)
            .values(
                patron_name=ANONYMIZED_NAME_PLACEHOLDER,
                patron_email=f"anon-{reg_id}{ANONYMIZED_EMAIL_DOMAIN}",
                patron_phone=None,
            )
        )
        anonymized += 1

    if anonymized > 0:
        await db.flush()
        logger.info(
            "Minor (under-18) retention: anonymized %d event registration records (retention=%d months)",
            anonymized,
            retention_months,
        )
    return anonymized


async def _anonymize_minor_attendance_records(
    db: AsyncSession,
    *,
    minor_ids: set[int],
    retention_months: int,
    held_patron_ids: set[int] = frozenset(),
) -> int:
    if not minor_ids:
        return 0

    cutoff_date = (datetime.now(timezone.utc) - timedelta(days=retention_months * 30)).date()
    target_ids = minor_ids - held_patron_ids

    if not target_ids:
        return 0

    base_select = (
        select(AttendanceCheckIn.id, AttendanceCheckIn.guest_email)
        .join(AttendanceSession, AttendanceCheckIn.session_id == AttendanceSession.id)
        .where(
            AttendanceSession.session_date < cutoff_date,
            AttendanceCheckIn.patron_id.in_(target_ids),
        )
    )

    result = await db.execute(base_select)
    rows = result.all()

    anonymized = 0
    for ci_id, email in rows:
        if email and email.endswith(ANONYMIZED_EMAIL_DOMAIN):
            continue
        await db.execute(
            update(AttendanceCheckIn)
            .where(AttendanceCheckIn.id == ci_id)
            .values(
                guest_name=None,
                guest_email=f"anon-{ci_id}{ANONYMIZED_EMAIL_DOMAIN}",
                guest_phone=None,
                library_card_number=None,
            )
        )
        anonymized += 1

    if anonymized > 0:
        await db.flush()
        logger.info(
            "Minor (under-18) retention: anonymized %d attendance records (retention=%d months)",
            anonymized,
            retention_months,
        )
    return anonymized
