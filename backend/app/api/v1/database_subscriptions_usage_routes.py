# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Database usage statistics and dashboard routes."""

from datetime import date, timedelta
from decimal import Decimal
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from ...core.database import get_db
from ...models.database_subscription import (
    DatabaseSubscription,
    DatabaseUsageStats,
)
from ...models.user import User
from ...schemas.database_subscription import (
    DatabaseUsageStatsBase,
    DatabaseUsageStatsResponse,
    DatabaseUsageStatsUpdate,
    UsageReportPreview,
    UsageReportRow,
    SubscriptionDashboard,
    SubscriptionExpirationAlert,
)
from .auth import get_current_user
from .dependencies import require_staff

router = APIRouter()


# ============ USAGE STATISTICS ============


@router.get(
    "/subscriptions/{subscription_id}/usage", response_model=List[DatabaseUsageStatsResponse]
)
async def get_subscription_usage(
    subscription_id: int,
    year: Optional[int] = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get usage statistics for a subscription (staff only)."""
    await require_staff(current_user)

    query = select(DatabaseUsageStats).where(DatabaseUsageStats.subscription_id == subscription_id)

    if year:
        query = query.where(DatabaseUsageStats.stat_year == year)

    query = query.order_by(
        DatabaseUsageStats.stat_year.desc(), DatabaseUsageStats.stat_month.desc()
    )
    # cost_per_use (response schema) is a model property that reads
    # self.subscription; without this the sync serialization pass lazy-loads it
    # and raises MissingGreenlet.
    query = query.options(selectinload(DatabaseUsageStats.subscription))
    result = await db.execute(query)
    return result.scalars().all()


@router.post("/subscriptions/{subscription_id}/usage", response_model=DatabaseUsageStatsResponse)
async def upsert_usage_stats(
    subscription_id: int,
    stats_in: DatabaseUsageStatsBase,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Create or update usage statistics for a subscription period (staff only).

    Upsert by (subscription_id, stat_year, stat_month). Re-posting the same
    month overwrites previous values rather than creating a duplicate row.
    Returns 200 with the resulting row in either case. subscription_id comes
    from the path, not the body.
    """
    await require_staff(current_user)

    sub_result = await db.execute(
        select(DatabaseSubscription).where(DatabaseSubscription.id == subscription_id)
    )
    if not sub_result.scalar_one_or_none():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Subscription not found")

    existing_result = await db.execute(
        select(DatabaseUsageStats).where(
            DatabaseUsageStats.subscription_id == subscription_id,
            DatabaseUsageStats.stat_year == stats_in.stat_year,
            DatabaseUsageStats.stat_month == stats_in.stat_month,
        )
    )
    existing = existing_result.scalar_one_or_none()

    payload = stats_in.model_dump()
    # data_source defaults to "manual" when unset; preserves existing value if present
    if payload.get("data_source") is None:
        payload["data_source"] = existing.data_source if existing else "manual"

    if existing is None:
        stats = DatabaseUsageStats(subscription_id=subscription_id, **payload)
        db.add(stats)
    else:
        for field, value in payload.items():
            setattr(existing, field, value)
        stats = existing

    await db.commit()
    # Name the relationship: a bare refresh() reloads columns only, and the
    # cost_per_use property in the response schema reads self.subscription.
    await db.refresh(stats, attribute_names=["subscription"])
    return stats


@router.put(
    "/subscriptions/{subscription_id}/usage/{stats_id}",
    response_model=DatabaseUsageStatsResponse,
)
async def update_usage_stats(
    subscription_id: int,
    stats_id: int,
    stats_in: DatabaseUsageStatsUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Partial update of an existing usage stats row (staff only)."""
    await require_staff(current_user)

    result = await db.execute(
        select(DatabaseUsageStats).where(
            DatabaseUsageStats.id == stats_id,
            DatabaseUsageStats.subscription_id == subscription_id,
        )
    )
    stats = result.scalar_one_or_none()
    if stats is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Usage stats row not found"
        )

    for field, value in stats_in.model_dump(exclude_unset=True).items():
        setattr(stats, field, value)

    await db.commit()
    await db.refresh(stats, attribute_names=["subscription"])
    return stats


@router.delete(
    "/subscriptions/{subscription_id}/usage/{stats_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_usage_stats(
    subscription_id: int,
    stats_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Delete a usage stats row (staff only). Used to correct period mistakes."""
    await require_staff(current_user)

    result = await db.execute(
        select(DatabaseUsageStats).where(
            DatabaseUsageStats.id == stats_id,
            DatabaseUsageStats.subscription_id == subscription_id,
        )
    )
    stats = result.scalar_one_or_none()
    if stats is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Usage stats row not found"
        )

    await db.delete(stats)
    await db.commit()


@router.get("/reports/usage", response_model=UsageReportPreview)
async def get_usage_report_preview(
    year: int = Query(..., ge=2000, le=2100),
    format: str = Query("json", pattern="^(json|csv|tsv)$"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """COUNTER R5 DR_D1 usage report (staff only).

    `format=json` returns a structured preview suitable for table rendering.
    `format=csv` or `format=tsv` returns a TSV file download conforming to
    the COUNTER R5 Code of Practice. The extension may say .csv for state
    library compatibility, but the contents are tab-separated.
    """
    await require_staff(current_user)

    from ...services.counter_report_service import (
        CounterReportService,
        DR_D1_COLUMNS,
        estimate_cost_per_use,
    )

    if format in ("csv", "tsv"):
        service = CounterReportService(db)
        tsv = await service.generate_dr_d1(year)
        filename = f"counter_dr_d1_{year}.tsv"

        def iterator():
            yield tsv

        return StreamingResponse(
            iterator(),
            media_type="text/tab-separated-values",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    # JSON preview
    from ...core.branding import branding

    sub_result = await db.execute(
        select(DatabaseSubscription)
        .options(
            selectinload(DatabaseSubscription.vendor),
            selectinload(DatabaseSubscription.usage_stats),
        )
        .order_by(DatabaseSubscription.name)
    )
    subs = sub_result.scalars().all()

    rows: list[UsageReportRow] = []
    totals = {col: 0 for col in DR_D1_COLUMNS if col not in ("Database", "Publisher", "Platform")}

    for sub in subs:
        year_stats = [s for s in (sub.usage_stats or []) if s.stat_year == year]
        if not year_stats:
            continue

        agg = {
            "searches_regular": sum(s.searches_regular or 0 for s in year_stats),
            "searches_federated": sum(s.searches_federated or 0 for s in year_stats),
            "searches_automated": sum(s.searches_automated or 0 for s in year_stats),
            "total_item_requests": sum(s.total_item_requests or 0 for s in year_stats),
            "unique_item_requests": sum(s.unique_item_requests or 0 for s in year_stats),
            "total_item_investigations": sum(s.total_item_investigations or 0 for s in year_stats),
            "unique_item_investigations": sum(
                s.unique_item_investigations or 0 for s in year_stats
            ),
            "no_license": sum(s.no_license or 0 for s in year_stats),
        }

        publisher = sub.vendor.name if sub.vendor else None
        platform = sub.vendor.short_name if sub.vendor and sub.vendor.short_name else publisher

        rows.append(
            UsageReportRow(
                subscription_id=sub.id,
                database=sub.name,
                publisher=publisher,
                platform=platform,
                annual_cost=sub.annual_cost,
                cost_per_use=estimate_cost_per_use(sub.annual_cost, agg["total_item_requests"]),
                **agg,
            )
        )

        totals["Searches_Regular"] += agg["searches_regular"]
        totals["Searches_Federated"] += agg["searches_federated"]
        totals["Searches_Automated"] += agg["searches_automated"]
        totals["Total_Item_Requests"] += agg["total_item_requests"]
        totals["Unique_Item_Requests"] += agg["unique_item_requests"]
        totals["Total_Item_Investigations"] += agg["total_item_investigations"]
        totals["Unique_Item_Investigations"] += agg["unique_item_investigations"]
        totals["No_License"] += agg["no_license"]

    return UsageReportPreview(
        year=year,
        institution_name=branding.library_name,
        rows=rows,
        totals=totals,
    )


# ============ DASHBOARD ============


@router.get("/dashboard", response_model=SubscriptionDashboard)
async def get_subscription_dashboard(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get subscription management dashboard (staff only)."""
    await require_staff(current_user)

    today = date.today()

    # Count by status
    active_count = (
        await db.execute(
            select(func.count(DatabaseSubscription.id)).where(
                DatabaseSubscription.is_active == True,
                DatabaseSubscription.subscription_end >= today,
            )
        )
    ).scalar() or 0

    expired_count = (
        await db.execute(
            select(func.count(DatabaseSubscription.id)).where(
                DatabaseSubscription.subscription_end < today
            )
        )
    ).scalar() or 0

    # Get subscriptions expiring within 60 days
    expiring_result = await db.execute(
        select(DatabaseSubscription)
        .options(selectinload(DatabaseSubscription.vendor))
        .where(
            DatabaseSubscription.is_active == True,
            DatabaseSubscription.subscription_end >= today,
            DatabaseSubscription.subscription_end <= today + timedelta(days=60),
        )
        .order_by(DatabaseSubscription.subscription_end)
        .limit(10)
    )
    expiring_subs = expiring_result.scalars().all()

    # Build expiration alerts
    expiring_alerts = []
    for sub in expiring_subs:
        if sub.is_expiring_soon:
            expiring_alerts.append(
                SubscriptionExpirationAlert(
                    id=sub.id,
                    name=sub.name,
                    vendor_name=sub.vendor.name if sub.vendor else None,
                    subscription_end=sub.subscription_end,
                    days_until_expiry=sub.days_until_expiry,
                    status=sub.status,
                    annual_cost=sub.annual_cost,
                    renewal_contact_email=sub.renewal_contact_email,
                )
            )

    # Calculate total annual cost
    total_cost = (
        await db.execute(
            select(func.sum(DatabaseSubscription.annual_cost)).where(
                DatabaseSubscription.is_active == True,
                DatabaseSubscription.subscription_end >= today,
            )
        )
    ).scalar() or Decimal("0")

    return SubscriptionDashboard(
        total_active=active_count,
        total_expired=expired_count,
        total_expiring_soon=len(expiring_alerts),
        total_annual_cost=total_cost,
        expiring_alerts=expiring_alerts,
        recently_renewed=[],  # Would need renewal tracking
        top_used=[],  # Would need usage aggregation
    )
