# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Retention job policy map, legal and litigation holds, and resolved challenger PII purge."""

from app.core.logging import get_logger
from datetime import datetime, timedelta, timezone
from sqlalchemy import and_, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from ..models.book_challenge import BookChallenge
from ..models.staff_safety import DataRetentionPolicy
from ..models.law_enforcement_request import LawEnforcementRequest, WorkflowStatus
from app.services.data_retention_rules_service import CHALLENGER_PII_RETENTION_MONTHS

logger = get_logger(__name__)


# Map purge job keys to data_retention_policies.data_type values
_JOB_DATA_TYPE_MAP = {
    "refresh_tokens_deleted": "patron_accounts",
    "password_history_cleaned": "patron_accounts",
    "consent_tokens_cleared": "patron_accounts",
    "email_blocks_cleaned": "patron_accounts",
    "scheduled_deletions_processed": "patron_accounts",
    "checkouts_anonymized": "circulation_records",
    "inactive_accounts_flagged": "patron_accounts",
    "access_logs_anonymized": "database_access_logs",
    "reading_logs_anonymized": "reading_programs",
}

# Jobs that anonymize/delete patron-linked records and must respect litigation holds.
_PATRON_SENSITIVE_JOBS = {
    "scheduled_deletions_processed",
    "checkouts_anonymized",
    "access_logs_anonymized",
    "event_registrations_retention",
    "attendance_records_retention",
    "reading_logs_anonymized",
}


async def _get_legal_holds(db: AsyncSession) -> dict[str, bool]:
    result = await db.execute(
        select(DataRetentionPolicy.data_type, DataRetentionPolicy.has_legal_hold_exception).where(
            DataRetentionPolicy.is_active == True
        )
    )
    return {row.data_type: row.has_legal_hold_exception for row in result.all()}


# Terminal statuses: request is resolved and no longer requires a hold.
_LE_TERMINAL_STATUSES = {
    WorkflowStatus.COMPLETED,
    WorkflowStatus.REJECTED,
    WorkflowStatus.WITHDRAWN,
}


async def get_litigation_hold_patron_ids(db: AsyncSession) -> set[int]:
    result = await db.execute(
        select(LawEnforcementRequest.patron_id).where(
            and_(
                LawEnforcementRequest.patron_id.isnot(None),
                LawEnforcementRequest.workflow_status.notin_(
                    [s.value for s in _LE_TERMINAL_STATUSES]
                ),
            )
        )
    )
    return {row[0] for row in result.all()}


async def has_active_litigation_hold(db: AsyncSession, patron_id: int) -> bool:
    result = await db.execute(
        select(LawEnforcementRequest.id)
        .where(
            and_(
                LawEnforcementRequest.patron_id == patron_id,
                LawEnforcementRequest.workflow_status.notin_(
                    [s.value for s in _LE_TERMINAL_STATUSES]
                ),
            )
        )
        .limit(1)
    )
    return result.scalar_one_or_none() is not None


async def purge_resolved_challenger_pii(db: AsyncSession) -> int:
    """Null challenger identity 12 months after a challenge is resolved.

    The reconsideration form on the public /banned-books page collects a name
    and contact alongside the objection. Keeping the challenge record forever
    serves transparency; keeping the identity of the person who filed it does
    not, so the identity ages out while the record stays.

    challenger_complaint is deliberately NOT purged. It is the substance of the
    objection and part of the institutional record, and the public transparency
    output is built from public_title/public_summary rather than from any of
    these fields, so nothing visible changes.

    Rows with a NULL date_resolved are untouched: the clock starts at
    resolution, and an open challenge still needs its contact details.
    """
    cutoff = datetime.now(timezone.utc) - timedelta(days=30 * CHALLENGER_PII_RETENTION_MONTHS)

    result = await db.execute(
        update(BookChallenge)
        .where(
            BookChallenge.date_resolved.is_not(None),
            BookChallenge.date_resolved < cutoff,
            or_(
                BookChallenge.challenger_name.is_not(None),
                BookChallenge.challenger_contact.is_not(None),
            ),
        )
        .values(challenger_name=None, challenger_contact=None)
    )

    purged = result.rowcount or 0
    if purged > 0:
        logger.info(
            "Purged challenger identity from %d challenge(s) resolved before %s",
            purged,
            cutoff.date(),
        )
    return purged
