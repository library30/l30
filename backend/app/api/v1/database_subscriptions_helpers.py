# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Helpers shared by the database subscription route modules."""

from datetime import date, datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ...models.database_subscription import (
    DatabaseSubscription,
    DatabaseUsageStats,
    SubscriptionStatus,
)


def update_subscription_status(subscription: DatabaseSubscription) -> None:
    today = date.today()

    if subscription.subscription_end < today:
        subscription.status = SubscriptionStatus.EXPIRED.value
    elif subscription.is_expiring_soon:
        subscription.status = SubscriptionStatus.EXPIRING_SOON.value
    elif subscription.trial_end and subscription.trial_end >= today:
        subscription.status = SubscriptionStatus.TRIAL.value
    elif subscription.subscription_start > today:
        subscription.status = SubscriptionStatus.PENDING.value
    else:
        subscription.status = SubscriptionStatus.ACTIVE.value


async def _increment_turnaway_stats(db: AsyncSession, subscription_id: int) -> None:
    now = datetime.now(timezone.utc)
    result = await db.execute(
        select(DatabaseUsageStats).where(
            DatabaseUsageStats.subscription_id == subscription_id,
            DatabaseUsageStats.stat_year == now.year,
            DatabaseUsageStats.stat_month == now.month,
        )
    )
    stats = result.scalar_one_or_none()
    if stats:
        stats.no_license = (stats.no_license or 0) + 1
    else:
        stats = DatabaseUsageStats(
            subscription_id=subscription_id,
            stat_year=now.year,
            stat_month=now.month,
            no_license=1,
            data_source="l30_enforcement",
        )
        db.add(stats)
