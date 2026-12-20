# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Database access logging routes."""

import ipaddress
from datetime import date
from hashlib import sha256
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from ...core.database import get_db
from ...models.database_subscription import (
    DatabaseAccessLog,
    DatabaseSubscription,
)
from ...models.user import User
from ...schemas.database_subscription import (
    ProxyUrlResponse,
)
from .auth import get_current_user_optional
from .database_subscriptions_helpers import _increment_turnaway_stats

router = APIRouter()


# ============ ACCESS LOGGING ============


@router.get("/access/{database_id}", response_model=ProxyUrlResponse)
async def check_database_access(
    database_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user_optional),
):
    """
    Check if a database is accessible without logging the access.

    Returns the appropriate access URL if available.
    """
    result = await db.execute(
        select(DatabaseSubscription)
        .options(selectinload(DatabaseSubscription.proxy_config))
        .where(DatabaseSubscription.id == database_id)
    )
    subscription = result.scalar_one_or_none()

    if not subscription:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Database not found")

    if not subscription.is_active or subscription.subscription_end < date.today():
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This database subscription is not currently available",
        )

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


@router.post("/access/{database_id}", status_code=status.HTTP_201_CREATED)
async def log_database_access(  # noqa: role-check -- public database access log, optional auth
    database_id: int,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user_optional),
):
    """
    Log database access and return the proxy URL.

    Called when a patron clicks on a database link.
    Returns the appropriate access URL.
    """
    result = await db.execute(
        select(DatabaseSubscription)
        .options(selectinload(DatabaseSubscription.proxy_config))
        .where(DatabaseSubscription.id == database_id)
    )
    subscription = result.scalar_one_or_none()

    if not subscription:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Database not found")

    if not subscription.is_active or subscription.subscription_end < date.today():
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This database subscription is not currently available",
        )

    # Enforce library card authentication requirement
    proxy_cfg = subscription.proxy_config
    if proxy_cfg and proxy_cfg.requires_library_card and not proxy_cfg.allows_guest_access:
        if current_user is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Library card authentication required to access this database. Please log in.",
            )

    # Determine client IP early (needed for concurrent check)
    client_ip = request.client.host if request.client else None

    # --- Concurrent user enforcement ---
    if subscription.simultaneous_users is not None:
        from ...services.concurrent_session_service import check_and_acquire_session

        admitted, active_count = await check_and_acquire_session(
            subscription_id=subscription.id,
            simultaneous_users=subscription.simultaneous_users,
            session_ttl_minutes=getattr(subscription, "session_ttl_minutes", None),
            user_id=current_user.id if current_user else None,
            ip_hash=sha256(client_ip.encode()).hexdigest()[:16] if client_ip else None,
        )

        if not admitted:
            # Log the turnaway
            turnaway_log = DatabaseAccessLog(
                subscription_id=database_id,
                user_id=current_user.id if current_user else None,
                patron_type=getattr(current_user, "patron_type", None) if current_user else None,
                user_role=str(current_user.role) if current_user else None,
                is_onsite=False,
                ip_hash=sha256(client_ip.encode()).hexdigest()[:16] if client_ip else None,
                access_method="web",
                referrer_type="a-z_list",
                success=False,
                error_type="license_limit",
            )
            db.add(turnaway_log)

            # Increment monthly turnaway stats
            await _increment_turnaway_stats(db, database_id)

            await db.commit()

            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail={
                    "error": "license_limit",
                    "message": (
                        f"All {subscription.simultaneous_users} access slots for "
                        f'"{subscription.name}" are currently in use. '
                        f"Please try again in a few minutes."
                    ),
                    "simultaneous_users": subscription.simultaneous_users,
                    "retry_after_seconds": 60,
                },
            )

    # Determine if on-site (check against proxy config IP ranges)
    is_onsite = False

    if client_ip and subscription.proxy_config and subscription.proxy_config.onsite_ip_ranges:
        try:
            client_addr = ipaddress.ip_address(client_ip)
            for cidr in subscription.proxy_config.onsite_ip_ranges:
                try:
                    if client_addr in ipaddress.ip_network(cidr, strict=False):
                        is_onsite = True
                        break
                except ValueError:
                    pass  # Skip malformed CIDR entries
        except ValueError:
            pass  # Skip malformed client IP (e.g., from proxy headers)

    # Hash IP for privacy
    ip_hash = sha256(client_ip.encode()).hexdigest()[:16] if client_ip else None

    # Create access log
    access_log = DatabaseAccessLog(
        subscription_id=database_id,
        user_id=current_user.id if current_user else None,
        patron_type=getattr(current_user, "patron_type", None) if current_user else "guest",
        user_role=str(current_user.role) if current_user else None,
        is_onsite=is_onsite,
        ip_hash=ip_hash,
        access_method="web",
        referrer_type="a-z_list",
        success=True,
    )
    db.add(access_log)
    await db.commit()

    # Return appropriate URL
    if is_onsite and not subscription.requires_proxy:
        return {"url": subscription.access_url, "proxied": False}

    return {"url": subscription.get_proxy_url(), "proxied": subscription.requires_proxy}
