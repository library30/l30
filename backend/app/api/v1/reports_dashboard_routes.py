# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Analytics summary routes consumed by the frontend analytics-api.ts."""

from datetime import date, datetime, timedelta, timezone


from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ...core.database import get_db
from ...models.catalog import CatalogItem
from ...models.circulation import Checkout, CheckoutStatus
from ...models.fine import Fine, FineStatus
from ...models.inventory import ItemCopy
from ...models.user import User
from .dependencies import require_staff

router = APIRouter()


# ============================================================================
# Missing Analytics Endpoints
# (consumed by frontend analytics-api.ts)
# ============================================================================


@router.get("/analytics/circulation")
async def get_circulation_stats(
    request: Request,
    days: int = Query(30, ge=1, le=365, description="Number of days for stats"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Get circulation analytics with trends."""
    from ...schemas.analytics import CirculationStats, StatsMetadata, TrendData

    now = datetime.now(timezone.utc)
    since = now - timedelta(days=days)
    prev_start = since - timedelta(days=days)

    # Current period counts
    total_q = select(func.count(Checkout.id)).where(Checkout.checked_out_at >= since)
    total_checkouts = (await db.execute(total_q)).scalar() or 0

    active_q = select(func.count(Checkout.id)).where(Checkout.status == CheckoutStatus.active)
    active_checkouts = (await db.execute(active_q)).scalar() or 0

    today_start = datetime.combine(date.today(), datetime.min.time())
    today_end = datetime.combine(date.today(), datetime.max.time())

    co_today_q = select(func.count(Checkout.id)).where(
        Checkout.checked_out_at >= today_start, Checkout.checked_out_at <= today_end
    )
    checkouts_today = (await db.execute(co_today_q)).scalar() or 0

    ret_today_q = select(func.count(Checkout.id)).where(
        Checkout.returned_at >= today_start, Checkout.returned_at <= today_end
    )
    returns_today = (await db.execute(ret_today_q)).scalar() or 0

    overdue_q = select(func.count(Checkout.id)).where(
        Checkout.status == CheckoutStatus.active,
        Checkout.due_date < now,
    )
    overdue_count = (await db.execute(overdue_q)).scalar() or 0

    unique_q = select(func.count(func.distinct(Checkout.user_id))).where(
        Checkout.checked_out_at >= since
    )
    unique_patrons = (await db.execute(unique_q)).scalar() or 0

    avg_daily = total_checkouts / days if days > 0 else 0

    # Turnover rate
    total_copies_q = select(func.count(ItemCopy.id))
    total_copies = (await db.execute(total_copies_q)).scalar() or 1
    turnover_rate = (total_checkouts / total_copies) * 100

    # Previous period for trends
    prev_total_q = select(func.count(Checkout.id)).where(
        Checkout.checked_out_at >= prev_start, Checkout.checked_out_at < since
    )
    prev_total = (await db.execute(prev_total_q)).scalar() or 0

    prev_overdue_q = select(func.count(Checkout.id)).where(
        Checkout.status == CheckoutStatus.active,
        Checkout.due_date < since,
    )
    prev_overdue = (await db.execute(prev_overdue_q)).scalar() or 0

    return CirculationStats(
        total_checkouts=total_checkouts,
        active_checkouts=active_checkouts,
        checkouts_today=checkouts_today,
        returns_today=returns_today,
        overdue_count=overdue_count,
        checkout_trend=TrendData.calculate(total_checkouts, prev_total),
        overdue_trend=TrendData.calculate(overdue_count, prev_overdue),
        unique_patrons=unique_patrons,
        avg_daily_checkouts=round(avg_daily, 2),
        turnover_rate=round(turnover_rate, 2),
        metadata=StatsMetadata(
            generated_at=now,
            cached=False,
            cache_ttl=300,
            time_window=f"{days}d",
        ),
    )


@router.get("/analytics/collection-health")
async def get_collection_health(
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Get collection health analytics."""
    from ...schemas.analytics import CollectionHealthStats, DormancyBreakdown, StatsMetadata

    now = datetime.now(timezone.utc)
    ninety_days_ago = now - timedelta(days=90)
    one_eighty_days_ago = now - timedelta(days=180)

    # Total items and available
    total_q = select(func.count(ItemCopy.id))
    total_items = (await db.execute(total_q)).scalar() or 0

    from ...models.inventory import ItemCondition

    avail_q = select(func.count(ItemCopy.id)).where(
        ItemCopy.condition.notin_([ItemCondition.WITHDRAWN, ItemCondition.DAMAGED])
    )
    total_available = (await db.execute(avail_q)).scalar() or 0

    # Last checkout per item for dormancy
    last_co = (
        select(Checkout.item_id, func.max(Checkout.checked_out_at).label("last_co"))
        .group_by(Checkout.item_id)
        .subquery()
    )

    # Active: last checkout < 90 days ago
    active_q = select(func.count(func.distinct(last_co.c.item_id))).where(
        last_co.c.last_co >= ninety_days_ago
    )
    active_count = (await db.execute(active_q)).scalar() or 0

    # Drifting: 90-180 days
    drifting_q = select(func.count(func.distinct(last_co.c.item_id))).where(
        last_co.c.last_co >= one_eighty_days_ago, last_co.c.last_co < ninety_days_ago
    )
    drifting_count = (await db.execute(drifting_q)).scalar() or 0

    # Dormant: 180+ days
    dormant_q = select(func.count(func.distinct(last_co.c.item_id))).where(
        last_co.c.last_co < one_eighty_days_ago
    )
    dormant_count = (await db.execute(dormant_q)).scalar() or 0

    total_tracked = active_count + drifting_count + dormant_count or 1

    # Utilization
    active_co_q = select(func.count(Checkout.id)).where(Checkout.status == CheckoutStatus.active)
    active_checkouts = (await db.execute(active_co_q)).scalar() or 0
    utilization = (active_checkouts / total_items * 100) if total_items > 0 else 0

    # Avg checkouts per item
    total_co_q = select(func.count(Checkout.id))
    total_checkouts = (await db.execute(total_co_q)).scalar() or 0
    avg_per_item = total_checkouts / total_items if total_items > 0 else 0

    # Never checked out
    checked_ids = select(func.distinct(Checkout.item_id)).subquery()
    never_q = select(func.count(CatalogItem.id)).where(CatalogItem.id.notin_(select(checked_ids)))
    never_checked = (await db.execute(never_q)).scalar() or 0

    # Damaged and missing
    damaged_q = select(func.count(ItemCopy.id)).where(ItemCopy.condition == ItemCondition.DAMAGED)
    damaged = (await db.execute(damaged_q)).scalar() or 0
    withdrawn_q = select(func.count(ItemCopy.id)).where(
        ItemCopy.condition == ItemCondition.WITHDRAWN
    )
    missing = (await db.execute(withdrawn_q)).scalar() or 0

    return CollectionHealthStats(
        total_items=total_items,
        total_available=total_available,
        dormancy=DormancyBreakdown(
            active_count=active_count,
            active_percentage=round(active_count / total_tracked * 100, 1),
            drifting_count=drifting_count,
            drifting_percentage=round(drifting_count / total_tracked * 100, 1),
            dormant_count=dormant_count,
            dormant_percentage=round(dormant_count / total_tracked * 100, 1),
        ),
        utilization_rate=round(utilization, 2),
        avg_checkouts_per_item=round(avg_per_item, 2),
        never_checked_out=never_checked,
        damaged_items=damaged,
        missing_items=missing,
        metadata=StatsMetadata(
            generated_at=now,
            cached=False,
            cache_ttl=300,
            time_window="all",
        ),
    )


@router.get("/analytics/patron-engagement")
async def get_patron_engagement(
    request: Request,
    days: int = Query(30, ge=1, le=365, description="Number of days"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Get patron engagement analytics."""
    from ...schemas.analytics import PatronEngagementStats, StatsMetadata, TrendData

    now = datetime.now(timezone.utc)
    since = now - timedelta(days=days)
    prev_start = since - timedelta(days=days)
    dormant_threshold = now - timedelta(days=180)

    total_q = select(func.count(User.id)).where(User.role == "patron")
    total_patrons = (await db.execute(total_q)).scalar() or 0

    active_q = select(func.count(func.distinct(Checkout.user_id))).where(
        Checkout.checked_out_at >= since
    )
    active_patrons = (await db.execute(active_q)).scalar() or 0

    new_q = select(func.count(User.id)).where(User.created_at >= since, User.role == "patron")
    new_patrons = (await db.execute(new_q)).scalar() or 0

    # Dormant: patrons whose last checkout is 180+ days ago
    last_co = (
        select(Checkout.user_id, func.max(Checkout.checked_out_at).label("last_co"))
        .group_by(Checkout.user_id)
        .subquery()
    )
    dormant_q = select(func.count(last_co.c.user_id)).where(last_co.c.last_co < dormant_threshold)
    dormant_patrons = (await db.execute(dormant_q)).scalar() or 0

    engagement_rate = (active_patrons / total_patrons * 100) if total_patrons > 0 else 0

    # Avg checkouts per active patron
    co_count_q = select(func.count(Checkout.id)).where(Checkout.checked_out_at >= since)
    total_co = (await db.execute(co_count_q)).scalar() or 0
    avg_per_patron = total_co / active_patrons if active_patrons > 0 else 0

    # Retention: patrons active in both current and previous period
    prev_active_q = (
        select(func.distinct(Checkout.user_id))
        .where(Checkout.checked_out_at >= prev_start, Checkout.checked_out_at < since)
        .subquery()
    )
    retained_q = select(func.count(func.distinct(Checkout.user_id))).where(
        Checkout.checked_out_at >= since,
        Checkout.user_id.in_(select(prev_active_q)),
    )
    retained = (await db.execute(retained_q)).scalar() or 0
    prev_active_count_q = select(func.count()).select_from(prev_active_q)
    prev_active_count = (await db.execute(prev_active_count_q)).scalar() or 0
    retention_rate = (retained / prev_active_count * 100) if prev_active_count > 0 else 0

    # Trends
    prev_active_total_q = select(func.count(func.distinct(Checkout.user_id))).where(
        Checkout.checked_out_at >= prev_start, Checkout.checked_out_at < since
    )
    prev_active_total = (await db.execute(prev_active_total_q)).scalar() or 0

    prev_new_q = select(func.count(User.id)).where(
        User.created_at >= prev_start, User.created_at < since, User.role == "patron"
    )
    prev_new = (await db.execute(prev_new_q)).scalar() or 0

    return PatronEngagementStats(
        total_patrons=total_patrons,
        active_patrons=active_patrons,
        new_patrons=new_patrons,
        dormant_patrons=dormant_patrons,
        engagement_rate=round(engagement_rate, 2),
        avg_checkouts_per_patron=round(avg_per_patron, 2),
        retention_rate=round(retention_rate, 2),
        engagement_trend=TrendData.calculate(active_patrons, prev_active_total),
        new_patrons_trend=TrendData.calculate(new_patrons, prev_new),
        metadata=StatsMetadata(
            generated_at=now,
            cached=False,
            cache_ttl=300,
            time_window=f"{days}d",
        ),
    )


@router.get("/analytics/reading")
async def get_reading_stats(
    request: Request,
    days: int = Query(30, ge=1, le=365, description="Number of days"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Get reading analytics."""
    from ...models.reading import ReadingLogEntry, ReadingRegistration
    from ...schemas.analytics import ReadingStats, StatsMetadata, TrendData

    now = datetime.now(timezone.utc)
    since = now - timedelta(days=days)
    prev_start = since - timedelta(days=days)

    base = select(
        func.coalesce(func.sum(ReadingLogEntry.minutes_read), 0),
        func.coalesce(func.sum(ReadingLogEntry.books_read), 0),
        func.coalesce(func.sum(ReadingLogEntry.pages_read), 0),
        func.count(ReadingLogEntry.id),
        func.avg(ReadingLogEntry.rating),
    ).where(ReadingLogEntry.logged_at >= since)
    row = (await db.execute(base)).one()
    total_minutes = int(row[0])
    total_books = int(row[1])
    total_pages = int(row[2])
    entry_count = int(row[3])
    avg_rating = round(float(row[4]), 2) if row[4] else None

    avg_min_session = total_minutes / entry_count if entry_count > 0 else 0
    avg_pages_session = total_pages / entry_count if entry_count > 0 else 0

    participants_q = (
        select(func.count(func.distinct(ReadingRegistration.user_id)))
        .join(ReadingLogEntry, ReadingLogEntry.registration_id == ReadingRegistration.id)
        .where(ReadingLogEntry.logged_at >= since)
    )
    total_participants = (await db.execute(participants_q)).scalar() or 0

    # Previous period for trends
    prev_base = select(
        func.coalesce(func.sum(ReadingLogEntry.minutes_read), 0),
        func.coalesce(func.sum(ReadingLogEntry.books_read), 0),
    ).where(ReadingLogEntry.logged_at >= prev_start, ReadingLogEntry.logged_at < since)
    prev_row = (await db.execute(prev_base)).one()
    prev_minutes = int(prev_row[0])
    prev_books = int(prev_row[1])

    return ReadingStats(
        total_minutes_read=total_minutes,
        total_books_completed=total_books,
        total_pages_read=total_pages,
        total_participants=total_participants,
        avg_minutes_per_session=round(avg_min_session, 2),
        avg_pages_per_session=round(avg_pages_session, 2),
        avg_rating=avg_rating,
        minutes_trend=TrendData.calculate(total_minutes, prev_minutes),
        books_trend=TrendData.calculate(total_books, prev_books),
        metadata=StatsMetadata(
            generated_at=now,
            cached=False,
            cache_ttl=300,
            time_window=f"{days}d",
        ),
    )


@router.get("/analytics/fines")
async def get_fine_stats(
    request: Request,
    days: int = Query(30, ge=1, le=365, description="Number of days"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Get fine analytics."""
    from ...schemas.analytics import FineStats, StatsMetadata, TrendData

    now = datetime.now(timezone.utc)
    since = now - timedelta(days=days)
    prev_start = since - timedelta(days=days)
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)

    # Outstanding
    outstanding_q = select(func.coalesce(func.sum(Fine.amount - Fine.amount_paid), 0)).where(
        Fine.status == FineStatus.unpaid
    )
    outstanding_total = float((await db.execute(outstanding_q)).scalar() or 0)

    patrons_q = select(func.count(func.distinct(Fine.user_id))).where(
        Fine.status == FineStatus.unpaid
    )
    patrons_with_fines = (await db.execute(patrons_q)).scalar() or 0

    # Paid this month
    paid_q = select(func.coalesce(func.sum(Fine.amount_paid), 0)).where(Fine.paid_at >= month_start)
    paid_this_month = float((await db.execute(paid_q)).scalar() or 0)

    # Waived this month
    waived_q = select(func.coalesce(func.sum(Fine.amount), 0)).where(
        Fine.status == FineStatus.waived, Fine.waived_at >= month_start
    )
    waived_this_month = float((await db.execute(waived_q)).scalar() or 0)

    # Collection rate
    total_issued_q = select(func.coalesce(func.sum(Fine.amount), 0)).where(Fine.created_at >= since)
    total_issued = float((await db.execute(total_issued_q)).scalar() or 0)
    total_collected_q = select(func.coalesce(func.sum(Fine.amount_paid), 0)).where(
        Fine.created_at >= since
    )
    total_collected = float((await db.execute(total_collected_q)).scalar() or 0)
    collection_rate = (total_collected / total_issued * 100) if total_issued > 0 else 0

    # Outstanding trend
    prev_outstanding_q = select(func.coalesce(func.sum(Fine.amount - Fine.amount_paid), 0)).where(
        Fine.status == FineStatus.unpaid, Fine.created_at < since
    )
    prev_outstanding = float((await db.execute(prev_outstanding_q)).scalar() or 0)

    return FineStats(
        outstanding_total=round(outstanding_total, 2),
        patrons_with_fines=patrons_with_fines,
        paid_this_month=round(paid_this_month, 2),
        waived_this_month=round(waived_this_month, 2),
        collection_rate=round(collection_rate, 2),
        outstanding_trend=TrendData.calculate(outstanding_total, prev_outstanding),
        metadata=StatsMetadata(
            generated_at=now,
            cached=False,
            cache_ttl=300,
            time_window=f"{days}d",
        ),
    )


@router.get("/analytics/dashboard")
async def get_analytics_dashboard(
    request: Request,
    days: int = Query(30, ge=1, le=365, description="Number of days"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Get unified analytics dashboard (all stats combined)."""
    from ...schemas.analytics import AnalyticsDashboardResponse, StatsMetadata

    circ = await get_circulation_stats(request, days, db, current_user)
    reading = await get_reading_stats(request, days, db, current_user)
    engagement = await get_patron_engagement(request, days, db, current_user)
    health = await get_collection_health(request, db, current_user)
    fines = await get_fine_stats(request, days, db, current_user)

    now = datetime.now(timezone.utc)
    return AnalyticsDashboardResponse(
        circulation=circ,
        reading=reading,
        patron_engagement=engagement,
        collection_health=health,
        fines=fines,
        metadata=StatsMetadata(
            generated_at=now,
            cached=False,
            cache_ttl=300,
            time_window=f"{days}d",
        ),
    )
