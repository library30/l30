# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Database renewal notification and proxy URL generation routes."""

from typing import List

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from ...core.database import get_db
from ...core.shortcuts import get_or_404
from ...models.database_subscription import (
    DatabaseRenewalNotification,
    DatabaseSubscription,
)
from ...models.user import User
from ...schemas.database_subscription import (
    ProxyUrlRequest,
    ProxyUrlResponse,
    RenewalNotificationResponse,
)
from .auth import get_current_user
from .dependencies import require_staff

router = APIRouter()


# ============ RENEWAL NOTIFICATIONS ============


@router.get(
    "/subscriptions/{subscription_id}/notifications",
    response_model=List[RenewalNotificationResponse],
)
async def get_renewal_notifications(
    subscription_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get renewal notification history for a subscription (staff only)."""
    await require_staff(current_user)

    result = await db.execute(
        select(DatabaseRenewalNotification)
        .where(DatabaseRenewalNotification.subscription_id == subscription_id)
        .order_by(DatabaseRenewalNotification.sent_at.desc())
    )
    return result.scalars().all()


# ============ PROXY URL GENERATION ============


@router.post("/generate-proxy-url", response_model=ProxyUrlResponse)
async def generate_proxy_url(
    request: ProxyUrlRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Generate a proxy URL for a database (any authenticated user)."""
    result = await db.execute(
        select(DatabaseSubscription)
        .options(selectinload(DatabaseSubscription.proxy_config))
        .where(DatabaseSubscription.id == request.database_id)
    )
    subscription = result.scalar_one_or_none()

    if not subscription:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Database not found")

    return ProxyUrlResponse(
        database_id=subscription.id,
        database_name=subscription.name,
        original_url=subscription.access_url,
        proxy_url=subscription.get_proxy_url(),
        requires_authentication=subscription.requires_proxy
        and subscription.proxy_config.requires_library_card
        if subscription.proxy_config
        else False,
    )


@router.get("/subscriptions/{subscription_id}/active-sessions")
async def get_active_sessions(
    subscription_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get current active session count for a subscription (staff only)."""
    await require_staff(current_user)

    subscription = await get_or_404(
        db, DatabaseSubscription, subscription_id, "Subscription not found"
    )

    from ...services.concurrent_session_service import (
        get_active_session_count,
        DEFAULT_SESSION_TTL_MINUTES,
    )

    count = await get_active_session_count(subscription_id)

    return {
        "subscription_id": subscription_id,
        "database_name": subscription.name,
        "active_sessions": count,
        "simultaneous_users_limit": subscription.simultaneous_users,
        "session_ttl_minutes": subscription.session_ttl_minutes or DEFAULT_SESSION_TTL_MINUTES,
        "redis_available": count is not None,
    }
