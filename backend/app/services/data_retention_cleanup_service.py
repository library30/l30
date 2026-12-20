# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Cleanup of expired tokens, password history, consent tokens, email blocks, journey events, agent conversations, and AI usage logs."""

from app.core.logging import get_logger
from datetime import datetime, timedelta, timezone
from sqlalchemy import and_, delete, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from ..models.journey_instrumentation import JourneyEvent
from ..models.ai_agents import AgentConversation
from ..models.ai_guardrails import AIUsageLog
from ..models.user import DeletedEmail, PasswordHistory, RefreshToken, User
from app.services.data_retention_rules_service import (
    AI_CONVERSATION_RETENTION_DAYS,
    AI_USAGE_LOG_RETENTION_DAYS,
    AI_USAGE_LOG_TEXT_SCRUB_DAYS,
    CONSENT_TOKEN_CLEANUP_DAYS,
    JOURNEY_EVENT_RETENTION_DAYS,
    PASSWORD_HISTORY_KEEP_COUNT,
    REFRESH_TOKEN_CLEANUP_DAYS,
)

logger = get_logger(__name__)


async def cleanup_expired_refresh_tokens(db: AsyncSession) -> int:
    cutoff = datetime.now(timezone.utc) - timedelta(days=REFRESH_TOKEN_CLEANUP_DAYS)

    result = await db.execute(
        delete(RefreshToken).where(
            or_(
                # Expired tokens past grace period
                and_(
                    RefreshToken.expires_at.isnot(None),
                    RefreshToken.expires_at < cutoff,
                ),
                # Revoked tokens past grace period
                and_(
                    RefreshToken.revoked_at.isnot(None),
                    RefreshToken.revoked_at < cutoff,
                ),
            )
        )
    )

    deleted_count = result.rowcount
    if deleted_count > 0:
        logger.info(f"Cleaned up {deleted_count} expired/revoked refresh tokens")

    return deleted_count


async def cleanup_excess_password_history(db: AsyncSession) -> int:
    # Bulk delete excess password history using a window function subquery
    from sqlalchemy import func as sa_func

    # Subquery: rank each entry per user by recency
    ranked = (
        select(
            PasswordHistory.id,
            sa_func.row_number()
            .over(
                partition_by=PasswordHistory.user_id,
                order_by=PasswordHistory.created_at.desc(),
            )
            .label("rn"),
        )
    ).subquery()

    # Find IDs to delete (rank > keep count)
    ids_to_delete = select(ranked.c.id).where(ranked.c.rn > PASSWORD_HISTORY_KEEP_COUNT)

    result = await db.execute(delete(PasswordHistory).where(PasswordHistory.id.in_(ids_to_delete)))
    total_deleted = result.rowcount

    if total_deleted > 0:
        logger.info(f"Cleaned up {total_deleted} excess password history entries")

    return total_deleted


async def cleanup_expired_consent_tokens(db: AsyncSession) -> int:
    cutoff = datetime.now(timezone.utc) - timedelta(days=CONSENT_TOKEN_CLEANUP_DAYS)

    result = await db.execute(
        update(User)
        .where(
            and_(
                User.parental_consent_token.isnot(None),
                User.parental_consent_token_expires.isnot(None),
                User.parental_consent_token_expires < cutoff,
            )
        )
        .values(
            parental_consent_token=None,
            parental_consent_token_expires=None,
        )
    )

    cleared_count = result.rowcount
    if cleared_count > 0:
        logger.info(f"Cleared {cleared_count} expired parental consent tokens")

    return cleared_count


async def cleanup_expired_email_blocks(db: AsyncSession) -> int:
    now = datetime.now(timezone.utc)

    result = await db.execute(delete(DeletedEmail).where(DeletedEmail.block_expires_at < now))

    deleted_count = result.rowcount
    if deleted_count > 0:
        logger.info(f"Cleaned up {deleted_count} expired email re-registration blocks")

    return deleted_count


async def cleanup_old_journey_events(db: AsyncSession) -> int:
    cutoff = datetime.now(timezone.utc) - timedelta(days=JOURNEY_EVENT_RETENTION_DAYS)

    result = await db.execute(delete(JourneyEvent).where(JourneyEvent.event_timestamp < cutoff))

    deleted_count = result.rowcount
    if deleted_count > 0:
        logger.info(
            f"Deleted {deleted_count} journey events older than {JOURNEY_EVENT_RETENTION_DAYS} days"
        )

    return deleted_count


async def cleanup_old_agent_conversations(db: AsyncSession) -> int:
    cutoff = datetime.now(timezone.utc) - timedelta(days=AI_CONVERSATION_RETENTION_DAYS)
    result = await db.execute(
        delete(AgentConversation).where(AgentConversation.created_at < cutoff)
    )
    deleted_count = result.rowcount
    if deleted_count > 0:
        logger.info(
            f"Deleted {deleted_count} agent conversations older than {AI_CONVERSATION_RETENTION_DAYS} days"
        )
    return deleted_count


async def cleanup_ai_usage_logs(db: AsyncSession) -> int:
    now = datetime.now(timezone.utc)
    # Scrub the sensitive prompt/response text early but keep the metadata row
    # (tokens, timing, guardrails) for the audit trail.
    scrub_cutoff = now - timedelta(days=AI_USAGE_LOG_TEXT_SCRUB_DAYS)
    scrub_result = await db.execute(
        update(AIUsageLog)
        .where(and_(AIUsageLog.created_at < scrub_cutoff, AIUsageLog.prompt_preview.is_not(None)))
        .values(prompt_preview=None, response_preview=None, system_prompt_used=None)
    )
    if scrub_result.rowcount > 0:
        logger.info(
            f"Scrubbed text from {scrub_result.rowcount} AI usage logs older than {AI_USAGE_LOG_TEXT_SCRUB_DAYS} days"
        )

    delete_cutoff = now - timedelta(days=AI_USAGE_LOG_RETENTION_DAYS)
    result = await db.execute(delete(AIUsageLog).where(AIUsageLog.created_at < delete_cutoff))
    deleted_count = result.rowcount
    if deleted_count > 0:
        logger.info(
            f"Deleted {deleted_count} AI usage logs older than {AI_USAGE_LOG_RETENTION_DAYS} days"
        )
    return deleted_count
