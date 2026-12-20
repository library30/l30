# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Data retention service. Callers import from here; run_all_retention_jobs stays in this file and the jobs it runs live in the data_retention_*_service modules re-exported below."""

from app.core.logging import get_logger
from sqlalchemy.ext.asyncio import AsyncSession
from app.services.data_retention_rules_service import (
    ACCESS_LOG_RETENTION_DAYS,
    AI_CONVERSATION_RETENTION_DAYS,
    AI_USAGE_LOG_RETENTION_DAYS,
    AI_USAGE_LOG_TEXT_SCRUB_DAYS,
    CHALLENGER_PII_RETENTION_MONTHS,
    CHECKOUT_ANONYMIZE_YEARS,
    CONSENT_TOKEN_CLEANUP_DAYS,
    DEFAULT_MINOR_RETENTION_MONTHS,
    EMAIL_BLOCK_PERIOD_DAYS,
    INACTIVE_ACCOUNT_YEARS,
    JOURNEY_EVENT_RETENTION_DAYS,
    PASSWORD_HISTORY_KEEP_COUNT,
    REFRESH_TOKEN_CLEANUP_DAYS,
    hash_email_for_block,
)
from app.services.data_retention_rules_service import (
    _get_minor_patron_emails,
    _get_minor_patron_ids,
    _get_minor_retention_months,
)
from app.services.data_retention_cleanup_service import (
    cleanup_ai_usage_logs,
    cleanup_excess_password_history,
    cleanup_expired_consent_tokens,
    cleanup_expired_email_blocks,
    cleanup_expired_refresh_tokens,
    cleanup_old_agent_conversations,
    cleanup_old_journey_events,
)
from app.services.data_retention_deletion_service import (
    process_scheduled_deletions,
    scrub_user_pii,
)
from app.services.data_retention_anonymize_service import (
    ANONYMIZED_PATRON_EMAIL,
    anonymize_old_access_logs,
    anonymize_old_checkouts,
    anonymize_old_reading_log_entries,
    flag_inactive_accounts,
    get_or_create_anonymized_patron,
)
from app.services.data_retention_anonymize_service import (
    _anonymize_minor_access_logs,
    _anonymize_minor_checkouts,
)
from app.services.data_retention_events_service import (
    ANONYMIZED_EMAIL_DOMAIN,
    ANONYMIZED_NAME_PLACEHOLDER,
    anonymize_old_attendance_records,
    anonymize_old_event_registrations,
)
from app.services.data_retention_events_service import (
    _anonymize_minor_attendance_records,
    _anonymize_minor_event_registrations,
)
from app.services.data_retention_holds_service import (
    get_litigation_hold_patron_ids,
    has_active_litigation_hold,
    purge_resolved_challenger_pii,
)
from app.services.data_retention_holds_service import (
    _JOB_DATA_TYPE_MAP,
    _PATRON_SENSITIVE_JOBS,
    _get_legal_holds,
)

logger = get_logger(__name__)

__all__ = [
    "ACCESS_LOG_RETENTION_DAYS",
    "AI_CONVERSATION_RETENTION_DAYS",
    "AI_USAGE_LOG_RETENTION_DAYS",
    "AI_USAGE_LOG_TEXT_SCRUB_DAYS",
    "CHALLENGER_PII_RETENTION_MONTHS",
    "CHECKOUT_ANONYMIZE_YEARS",
    "CONSENT_TOKEN_CLEANUP_DAYS",
    "DEFAULT_MINOR_RETENTION_MONTHS",
    "EMAIL_BLOCK_PERIOD_DAYS",
    "INACTIVE_ACCOUNT_YEARS",
    "JOURNEY_EVENT_RETENTION_DAYS",
    "PASSWORD_HISTORY_KEEP_COUNT",
    "REFRESH_TOKEN_CLEANUP_DAYS",
    "hash_email_for_block",
    "cleanup_ai_usage_logs",
    "cleanup_excess_password_history",
    "cleanup_expired_consent_tokens",
    "cleanup_expired_email_blocks",
    "cleanup_expired_refresh_tokens",
    "cleanup_old_agent_conversations",
    "cleanup_old_journey_events",
    "process_scheduled_deletions",
    "scrub_user_pii",
    "ANONYMIZED_PATRON_EMAIL",
    "anonymize_old_access_logs",
    "anonymize_old_checkouts",
    "anonymize_old_reading_log_entries",
    "flag_inactive_accounts",
    "get_or_create_anonymized_patron",
    "ANONYMIZED_EMAIL_DOMAIN",
    "ANONYMIZED_NAME_PLACEHOLDER",
    "anonymize_old_attendance_records",
    "anonymize_old_event_registrations",
    "get_litigation_hold_patron_ids",
    "has_active_litigation_hold",
    "purge_resolved_challenger_pii",
    "run_all_retention_jobs",
]


async def run_all_retention_jobs(db: AsyncSession) -> dict:
    results: dict = {
        "refresh_tokens_deleted": 0,
        "password_history_cleaned": 0,
        "consent_tokens_cleared": 0,
        "email_blocks_cleaned": 0,
        "journey_events_deleted": 0,
        "ai_conversations_deleted": 0,
        "ai_usage_logs_deleted": 0,
        "scheduled_deletions_processed": 0,
        "checkouts_anonymized": 0,
        "inactive_accounts_flagged": 0,
        "event_registrations_retention": {},
        "attendance_records_retention": {},
        "access_logs_anonymized": 0,
        "reading_logs_anonymized": 0,
        "challenger_pii_purged": 0,
        "minor_records_anonymized": 0,
    }

    # Query Minor (under-18) retention period and current minor patron IDs
    minor_retention_months = await _get_minor_retention_months(db)
    minor_ids = await _get_minor_patron_ids(db)
    if minor_ids:
        logger.info(
            "Minor (under-18) retention: %d minor patron(s), retention=%d months",
            len(minor_ids),
            minor_retention_months,
        )

    jobs = [
        ("refresh_tokens_deleted", cleanup_expired_refresh_tokens),
        ("password_history_cleaned", cleanup_excess_password_history),
        ("consent_tokens_cleared", cleanup_expired_consent_tokens),
        ("email_blocks_cleaned", cleanup_expired_email_blocks),
        ("journey_events_deleted", cleanup_old_journey_events),
        ("ai_conversations_deleted", cleanup_old_agent_conversations),
        ("ai_usage_logs_deleted", cleanup_ai_usage_logs),
        ("scheduled_deletions_processed", process_scheduled_deletions),
        ("checkouts_anonymized", anonymize_old_checkouts),
        ("inactive_accounts_flagged", flag_inactive_accounts),
        ("event_registrations_retention", anonymize_old_event_registrations),
        ("attendance_records_retention", anonymize_old_attendance_records),
        ("access_logs_anonymized", anonymize_old_access_logs),
        ("reading_logs_anonymized", anonymize_old_reading_log_entries),
        ("challenger_pii_purged", purge_resolved_challenger_pii),
    ]

    # Query legal holds once for all jobs
    legal_holds = await _get_legal_holds(db)

    # Query active law enforcement requests for patron-level litigation holds
    held_patron_ids = await get_litigation_hold_patron_ids(db)
    if held_patron_ids:
        logger.warning(
            "Litigation hold active: %d patron(s) excluded from retention jobs",
            len(held_patron_ids),
        )

    for key, func in jobs:
        try:
            # Check if a legal hold blocks this purge category
            data_type = _JOB_DATA_TYPE_MAP.get(key)
            if data_type and legal_holds.get(data_type, False):
                logger.info(f"Skipping purge for {key}: legal hold active on {data_type}")
                continue

            # Pass litigation-hold patron IDs to jobs that support it
            if key in _PATRON_SENSITIVE_JOBS:
                results[key] = await func(db, held_patron_ids=held_patron_ids)
            else:
                results[key] = await func(db)
            await db.commit()
        except Exception as e:  # noqa: BLE001 - per-iteration boundary: one retention job's failure must not crash the other jobs in the schedule
            await db.rollback()
            logger.warning("Retention job '%s' failed (skipping): %s", key, e)

    # Minor (under-18) retention: apply shorter retention period for current minors
    if minor_ids:
        minor_total = 0
        minor_emails = await _get_minor_patron_emails(db, minor_ids)

        minor_jobs = [
            ("minor_checkouts", _anonymize_minor_checkouts, {"minor_ids": minor_ids}),
            ("minor_access_logs", _anonymize_minor_access_logs, {"minor_ids": minor_ids}),
            (
                "minor_event_registrations",
                _anonymize_minor_event_registrations,
                {"minor_emails": minor_emails},
            ),
            ("minor_attendance", _anonymize_minor_attendance_records, {"minor_ids": minor_ids}),
        ]

        for label, job_func, kwargs in minor_jobs:
            try:
                count = await job_func(
                    db,
                    retention_months=minor_retention_months,
                    held_patron_ids=held_patron_ids,
                    **kwargs,
                )
                minor_total += count
                await db.commit()
            except Exception as e:  # noqa: BLE001 - per-iteration boundary: one minor-retention job's failure must not crash the other minor jobs
                await db.rollback()
                logger.warning("Minor retention job '%s' failed (skipping): %s", label, e)

        results["minor_records_anonymized"] = minor_total

    logger.info("Data retention jobs completed: %s", results)

    # #12: Emit per-type deletion counters for monitoring
    try:
        from ..core.metrics import increment

        for key, count in results.items():
            if isinstance(count, dict):
                # New retention summaries report multiple sub-counts.
                for subkey, subcount in count.items():
                    if isinstance(subcount, int) and subcount > 0:
                        increment(
                            "data_retention_records_deleted",
                            {"type": f"{key}.{subkey}"},
                            subcount,
                        )
            elif isinstance(count, int) and count > 0:
                increment("data_retention_records_deleted", {"type": key}, count)
    except Exception:  # noqa: BLE001 - best-effort metrics emission: metrics module failure must not impact retention job results returned to caller
        logger.debug("Failed to emit data retention deletion metrics")

    return results
