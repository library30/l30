# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""
Database Subscription Management API Endpoints.

Provides endpoints for:
- Database subscription CRUD (admin)
- Proxy configuration management
- Vendor management
- Public A-Z database list (patrons)
- Usage statistics
- Access logging
"""

from typing import List

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ...core.database import get_db
from ...core.shortcuts import get_or_404
from ...models.database_subscription import (
    DatabaseSubscription,
    DatabaseVendor,
    ProxyConfiguration,
)
from ...models.user import User, UserRole
from ...schemas.database_subscription import (
    DatabaseVendorCreate,
    DatabaseVendorResponse,
    DatabaseVendorUpdate,
    ProxyConfigurationCreate,
    ProxyConfigurationResponse,
    ProxyConfigurationUpdate,
)
from .auth import get_current_user
from .dependencies import require_staff
from .database_subscriptions_sushi_routes import router as sushi_router
from .database_subscriptions_list_routes import router as list_router
from .database_subscriptions_access_routes import router as access_router
from .database_subscriptions_usage_routes import router as usage_router
from .database_subscriptions_renewal_routes import router as renewal_router

router = APIRouter(prefix="/databases", tags=["databases"])


# ============ PROXY CONFIGURATION ============


@router.get("/proxy-configs", response_model=List[ProxyConfigurationResponse])
async def list_proxy_configs(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List all proxy configurations (staff only)."""
    await require_staff(current_user)

    result = await db.execute(select(ProxyConfiguration).order_by(ProxyConfiguration.name))
    return result.scalars().all()


@router.post(
    "/proxy-configs", response_model=ProxyConfigurationResponse, status_code=status.HTTP_201_CREATED
)
async def create_proxy_config(
    config_in: ProxyConfigurationCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Create a new proxy configuration (admin only)."""
    if current_user.role not in [UserRole.ADMIN, UserRole.SUPER_ADMIN, UserRole.DIRECTOR]:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Only admins can create proxy configs"
        )

    # If setting as default, unset other defaults
    if config_in.is_default:
        await db.execute(select(ProxyConfiguration).where(ProxyConfiguration.is_default == True))
        existing_defaults = (
            (
                await db.execute(
                    select(ProxyConfiguration).where(ProxyConfiguration.is_default == True)
                )
            )
            .scalars()
            .all()
        )
        for existing in existing_defaults:
            existing.is_default = False

    config = ProxyConfiguration(**config_in.model_dump(), created_by_id=current_user.id)
    db.add(config)
    await db.commit()
    await db.refresh(config)
    return config


@router.put("/proxy-configs/{config_id}", response_model=ProxyConfigurationResponse)
async def update_proxy_config(
    config_id: int,
    config_update: ProxyConfigurationUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Update a proxy configuration (admin only)."""
    if current_user.role not in [UserRole.ADMIN, UserRole.SUPER_ADMIN, UserRole.DIRECTOR]:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Only admins can update proxy configs"
        )

    config = await get_or_404(db, ProxyConfiguration, config_id, "Proxy configuration not found")

    update_data = config_update.model_dump(exclude_unset=True)

    # Handle default flag
    if update_data.get("is_default"):
        existing_defaults = (
            (
                await db.execute(
                    select(ProxyConfiguration).where(
                        ProxyConfiguration.is_default == True, ProxyConfiguration.id != config_id
                    )
                )
            )
            .scalars()
            .all()
        )
        for existing in existing_defaults:
            existing.is_default = False

    for field, value in update_data.items():
        setattr(config, field, value)

    await db.commit()
    await db.refresh(config)
    return config


@router.delete("/proxy-configs/{config_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_proxy_config(
    config_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Delete a proxy configuration (admin only)."""
    if current_user.role not in [UserRole.ADMIN, UserRole.SUPER_ADMIN, UserRole.DIRECTOR]:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Only admins can delete proxy configs"
        )

    config = await get_or_404(db, ProxyConfiguration, config_id, "Proxy configuration not found")

    # Check if any subscriptions use this config
    subs_using = await db.execute(
        select(func.count(DatabaseSubscription.id)).where(
            DatabaseSubscription.proxy_config_id == config_id
        )
    )
    if subs_using.scalar() > 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot delete proxy configuration that is in use by subscriptions",
        )

    await db.delete(config)
    await db.commit()


# ============ DATABASE VENDORS ============


@router.get("/vendors", response_model=List[DatabaseVendorResponse])
async def list_vendors(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List all database vendors (staff only)."""
    await require_staff(current_user)

    result = await db.execute(select(DatabaseVendor).order_by(DatabaseVendor.name))
    return result.scalars().all()


@router.post("/vendors", response_model=DatabaseVendorResponse, status_code=status.HTTP_201_CREATED)
async def create_vendor(
    vendor_in: DatabaseVendorCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Create a new database vendor (staff only)."""
    await require_staff(current_user)

    # Check for duplicate name
    existing = await db.execute(select(DatabaseVendor).where(DatabaseVendor.name == vendor_in.name))
    if existing.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Vendor with this name already exists"
        )

    vendor = DatabaseVendor(**vendor_in.model_dump())
    db.add(vendor)
    await db.commit()
    await db.refresh(vendor)
    return vendor


@router.put("/vendors/{vendor_id}", response_model=DatabaseVendorResponse)
async def update_vendor(
    vendor_id: int,
    vendor_update: DatabaseVendorUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Update a database vendor (staff only)."""
    await require_staff(current_user)

    vendor = await get_or_404(db, DatabaseVendor, vendor_id, "Vendor not found")

    update_data = vendor_update.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(vendor, field, value)

    await db.commit()
    await db.refresh(vendor)
    return vendor


@router.delete("/vendors/{vendor_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_vendor(
    vendor_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Delete a database vendor (admin only)."""
    if current_user.role not in [UserRole.ADMIN, UserRole.SUPER_ADMIN, UserRole.DIRECTOR]:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Only admins can delete vendors"
        )

    vendor = await get_or_404(db, DatabaseVendor, vendor_id, "Vendor not found")

    await db.delete(vendor)
    await db.commit()


# Keep extracted route groups at the end to preserve FastAPI match order.
router.include_router(sushi_router)
router.include_router(list_router)
router.include_router(access_router)
router.include_router(usage_router)
router.include_router(renewal_router)
