# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Retention periods, email block hashing, and minor-patron lookups."""

import hashlib
import os
from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from ..core.config import get_settings
from ..models.user import User, UserRole
from ..models.compliance_tracking import COPPACompliance

settings = get_settings()


# Retention periods (configurable)
REFRESH_TOKEN_CLEANUP_DAYS = 30  # Remove expired/revoked tokens after 30 days
PASSWORD_HISTORY_KEEP_COUNT = 5  # Keep only last 5 passwords
CONSENT_TOKEN_CLEANUP_DAYS = 30  # Remove expired consent tokens after 30 days
INACTIVE_ACCOUNT_YEARS = 3  # Archive accounts inactive for 3 years
CHECKOUT_ANONYMIZE_YEARS = 7  # Anonymize checkout records after 7 years
EMAIL_BLOCK_PERIOD_DAYS = 90  # Re-registration block period
ACCESS_LOG_RETENTION_DAYS = int(os.getenv("DATABASE_ACCESS_LOG_RETENTION_DAYS", "365"))
JOURNEY_EVENT_RETENTION_DAYS = 90
AI_CONVERSATION_RETENTION_DAYS = 90  # Delete patron chatbot transcripts after 90 days
AI_USAGE_LOG_RETENTION_DAYS = 90  # Delete AI tool usage logs after 90 days
AI_USAGE_LOG_TEXT_SCRUB_DAYS = 30  # Null prompt/response text after 30 days; keep metadata
CHALLENGER_PII_RETENTION_MONTHS = (
    12  # null challenger name/contact 12 months after a challenge resolves
)
DEFAULT_MINOR_RETENTION_MONTHS = (
    12  # under-18 minor-retention default if no COPPACompliance record exists
)


def hash_email_for_block(email: str) -> str:
    salt = settings.secret_key[:16] if hasattr(settings, "secret_key") else "lsc-email-salt"
    salted = f"{salt}:{email.lower().strip()}"
    return hashlib.sha256(salted.encode()).hexdigest()


async def _get_minor_retention_months(db: AsyncSession) -> int:
    result = await db.execute(select(COPPACompliance.minor_data_retention_months).limit(1))
    value = result.scalar_one_or_none()
    return value if value is not None else DEFAULT_MINOR_RETENTION_MONTHS


async def _get_minor_patron_ids(db: AsyncSession) -> set[int]:
    result = await db.execute(
        select(User.id).where(
            and_(
                User.is_active == True,
                or_(
                    User.role == UserRole.CHILD.value,
                    # date_of_birth is encrypted, so classify minors from the
                    # maintained under_18 flag rather than a SQL date comparison.
                    User.under_18.is_(True),
                ),
            )
        )
    )
    return {row[0] for row in result.all()}


async def _get_minor_patron_emails(db: AsyncSession, minor_ids: set[int]) -> set[str]:
    if not minor_ids:
        return set()
    # Email is encrypted: select the column (auto-decrypted) and lower app-side.
    result = await db.execute(select(User.email).where(User.id.in_(minor_ids)))
    return {row[0].lower() for row in result.all() if row[0]}
