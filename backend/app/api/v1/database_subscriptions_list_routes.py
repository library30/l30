# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Database subscription CRUD and the public A-Z database list."""

from datetime import date
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from ...core.database import get_db
from ...core.shortcuts import get_or_404
from ...models.database_subscription import (
    DatabaseSubscription,
    DatabaseVendor,
    ProxyConfiguration,
)
from ...models.user import User, UserRole
from ...schemas.database_subscription import (
    DatabaseAZListResponse,
    DatabaseSubscriptionCreate,
    DatabaseSubscriptionPublic,
    DatabaseSubscriptionResponse,
    DatabaseSubscriptionUpdate,
    DatabaseSubscriptionWithVendor,
)
from .auth import get_current_user, get_current_user_optional
from .dependencies import require_staff
from .database_subscriptions_helpers import update_subscription_status

router = APIRouter()


# ============ DATABASE SUBSCRIPTIONS ============


@router.get("/subscriptions", response_model=List[DatabaseSubscriptionWithVendor])
async def list_subscriptions(
    status_filter: Optional[str] = None,
    category: Optional[str] = None,
    vendor_id: Optional[int] = None,
    include_inactive: bool = False,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List all database subscriptions (staff only)."""
    await require_staff(current_user)

    query = select(DatabaseSubscription).options(selectinload(DatabaseSubscription.vendor))

    if not include_inactive:
        query = query.where(DatabaseSubscription.is_active == True)

    if status_filter:
        query = query.where(DatabaseSubscription.status == status_filter)

    if category:
        query = query.where(DatabaseSubscription.category == category)

    if vendor_id:
        query = query.where(DatabaseSubscription.vendor_id == vendor_id)

    query = query.order_by(DatabaseSubscription.name)
    result = await db.execute(query)
    subscriptions = result.scalars().all()

    # Update statuses before returning
    for sub in subscriptions:
        update_subscription_status(sub)

    await db.commit()
    return subscriptions


@router.get("/subscriptions/{subscription_id}", response_model=DatabaseSubscriptionWithVendor)
async def get_subscription(
    subscription_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get a specific database subscription (staff only)."""
    await require_staff(current_user)

    result = await db.execute(
        select(DatabaseSubscription)
        .options(selectinload(DatabaseSubscription.vendor))
        .where(DatabaseSubscription.id == subscription_id)
    )
    subscription = result.scalar_one_or_none()

    if not subscription:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Subscription not found")

    update_subscription_status(subscription)
    await db.commit()
    return subscription


@router.post(
    "/subscriptions",
    response_model=DatabaseSubscriptionResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_subscription(
    subscription_in: DatabaseSubscriptionCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Create a new database subscription (staff only)."""
    await require_staff(current_user)

    # Validate vendor exists
    if subscription_in.vendor_id:
        vendor_result = await db.execute(
            select(DatabaseVendor).where(DatabaseVendor.id == subscription_in.vendor_id)
        )
        if not vendor_result.scalar_one_or_none():
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Vendor not found")

    # Validate proxy config exists
    if subscription_in.proxy_config_id:
        config_result = await db.execute(
            select(ProxyConfiguration).where(
                ProxyConfiguration.id == subscription_in.proxy_config_id
            )
        )
        if not config_result.scalar_one_or_none():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail="Proxy configuration not found"
            )

    subscription = DatabaseSubscription(
        **subscription_in.model_dump(), created_by_id=current_user.id
    )
    update_subscription_status(subscription)

    db.add(subscription)
    await db.commit()
    await db.refresh(subscription)
    return subscription


@router.put("/subscriptions/{subscription_id}", response_model=DatabaseSubscriptionResponse)
async def update_subscription(
    subscription_id: int,
    subscription_update: DatabaseSubscriptionUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Update a database subscription (staff only)."""
    await require_staff(current_user)

    subscription = await get_or_404(
        db, DatabaseSubscription, subscription_id, "Subscription not found"
    )

    update_data = subscription_update.model_dump(exclude_unset=True)

    # Validate vendor if changing
    if "vendor_id" in update_data and update_data["vendor_id"]:
        vendor_result = await db.execute(
            select(DatabaseVendor).where(DatabaseVendor.id == update_data["vendor_id"])
        )
        if not vendor_result.scalar_one_or_none():
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Vendor not found")

    for field, value in update_data.items():
        setattr(subscription, field, value)

    update_subscription_status(subscription)
    await db.commit()
    await db.refresh(subscription)
    return subscription


@router.delete("/subscriptions/{subscription_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_subscription(
    subscription_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Delete a database subscription (admin only)."""
    if current_user.role not in [UserRole.ADMIN, UserRole.SUPER_ADMIN, UserRole.DIRECTOR]:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Only admins can delete subscriptions"
        )

    subscription = await get_or_404(
        db, DatabaseSubscription, subscription_id, "Subscription not found"
    )

    await db.delete(subscription)
    await db.commit()


# ============ PUBLIC A-Z DATABASE LIST ============


@router.get("/public/list", response_model=DatabaseAZListResponse)
async def get_public_database_list(
    category: Optional[str] = None,
    search: Optional[str] = None,
    featured_only: bool = False,
    db: AsyncSession = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user_optional),
):
    """
    Get the public A-Z database list for patrons.

    Returns active, non-expired databases with pre-generated proxy URLs.
    Filters by patron type restrictions if user is logged in.
    """
    query = (
        select(DatabaseSubscription)
        .options(selectinload(DatabaseSubscription.proxy_config))
        .where(
            DatabaseSubscription.is_active == True,
            DatabaseSubscription.subscription_end >= date.today(),
        )
    )

    if category:
        query = query.where(DatabaseSubscription.category == category)

    if featured_only:
        query = query.where(DatabaseSubscription.is_featured == True)

    if search:
        search_term = f"%{search}%"
        query = query.where(
            or_(
                DatabaseSubscription.name.ilike(search_term),
                DatabaseSubscription.description.ilike(search_term),
            )
        )

    query = query.order_by(DatabaseSubscription.display_order, DatabaseSubscription.name)
    result = await db.execute(query)
    subscriptions = result.scalars().all()

    # Build public response with proxy URLs
    public_databases = []
    for sub in subscriptions:
        # Check patron type restrictions
        if sub.patron_types_allowed and current_user:
            patron_type = getattr(current_user, "patron_type", None)
            if patron_type and patron_type not in sub.patron_types_allowed:
                continue

        _proxy_cfg = sub.proxy_config
        _requires_auth = bool(
            _proxy_cfg and _proxy_cfg.requires_library_card and not _proxy_cfg.allows_guest_access
        )
        public_databases.append(
            DatabaseSubscriptionPublic(
                id=sub.id,
                name=sub.name,
                short_name=sub.short_name,
                description=sub.description,
                category=sub.category,
                subjects=sub.subjects or [],
                proxy_url=sub.get_proxy_url(),
                mobile_url=sub.mobile_url,
                help_url=sub.help_url,
                is_featured=sub.is_featured,
                logo_url=sub.logo_url,
                patron_types_allowed=sub.patron_types_allowed or [],
                simultaneous_users=sub.simultaneous_users,
                requires_authentication=_requires_auth,
            )
        )

    # Get unique categories
    categories_result = await db.execute(
        select(DatabaseSubscription.category)
        .distinct()
        .where(
            DatabaseSubscription.is_active == True,
            DatabaseSubscription.subscription_end >= date.today(),
        )
    )
    categories = [row[0] for row in categories_result.all() if row[0]]

    return DatabaseAZListResponse(
        databases=public_databases, total=len(public_databases), categories=sorted(categories)
    )


@router.get("/public/{database_id}", response_model=DatabaseSubscriptionPublic)
async def get_public_database(
    database_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user_optional),
):
    """Get a specific database's public information with proxy URL."""
    result = await db.execute(
        select(DatabaseSubscription)
        .options(selectinload(DatabaseSubscription.proxy_config))
        .where(
            DatabaseSubscription.id == database_id,
            DatabaseSubscription.is_active == True,
            DatabaseSubscription.subscription_end >= date.today(),
        )
    )
    subscription = result.scalar_one_or_none()

    if not subscription:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Database not found")

    _proxy_cfg = subscription.proxy_config
    _requires_auth = bool(
        _proxy_cfg and _proxy_cfg.requires_library_card and not _proxy_cfg.allows_guest_access
    )
    return DatabaseSubscriptionPublic(
        id=subscription.id,
        name=subscription.name,
        short_name=subscription.short_name,
        description=subscription.description,
        category=subscription.category,
        subjects=subscription.subjects or [],
        proxy_url=subscription.get_proxy_url(),
        mobile_url=subscription.mobile_url,
        help_url=subscription.help_url,
        is_featured=subscription.is_featured,
        logo_url=subscription.logo_url,
        patron_types_allowed=subscription.patron_types_allowed or [],
        simultaneous_users=subscription.simultaneous_users,
        requires_authentication=_requires_auth,
    )
