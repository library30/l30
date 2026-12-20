# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Analytics dashboard report routes (popular items, trends, top readers, drifting items)."""

from app.core.logging import get_logger
from datetime import date, datetime, timedelta, timezone


from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ...core.database import get_db
from ...core.rate_limit import limiter
from ...models.catalog import CatalogItem
from ...models.circulation import Checkout
from ...models.inventory import ItemCopy
from ...models.user import User
from ...schemas.analytics import (
    CirculationTrendsResponse,
    DriftingItem,
    DriftingItemsResponse,
    PopularItem,
    PopularItemsResponse,
    TopReader,
    TopReadersResponse,
    TrendDataPoint,
)
from .dependencies import require_staff

logger = get_logger(__name__)
router = APIRouter()


# ============================================================================
# Analytics Dashboard Endpoints
# ============================================================================


@router.get("/analytics/popular-items", response_model=PopularItemsResponse)
async def get_popular_items(
    days: int = Query(30, ge=1, le=365, description="Number of days for popularity metrics"),
    limit: int = Query(10, ge=1, le=50, description="Number of items to return"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Get most popular items by checkout count."""

    since = datetime.now(timezone.utc) - timedelta(days=days)

    # Get checkout counts with catalog item details in a single query using JOIN
    query = (
        select(
            CatalogItem.id,
            CatalogItem.title,
            CatalogItem.author,
            CatalogItem.item_type,
            func.count(Checkout.id).label("checkout_count"),
        )
        .join(CatalogItem, Checkout.item_id == CatalogItem.id)
        .where(Checkout.checked_out_at >= since)
        .group_by(CatalogItem.id, CatalogItem.title, CatalogItem.author, CatalogItem.item_type)
        .order_by(func.count(Checkout.id).desc())
        .limit(limit)
    )

    result = await db.execute(query)
    popular = result.all()

    items = [
        PopularItem(
            catalog_item_id=item_id,
            title=title,
            author=author,
            checkout_count=checkout_count,
            item_type=item_type,
        )
        for item_id, title, author, item_type, checkout_count in popular
    ]

    # Get total unique items checked out in period
    total_query = select(func.count(func.distinct(Checkout.item_id))).where(
        Checkout.checked_out_at >= since
    )
    total_result = await db.execute(total_query)
    total_unique = total_result.scalar() or 0

    return PopularItemsResponse(
        items=items,
        period_days=days,
        total_unique_items=total_unique,
    )


@router.get("/analytics/circulation-trends", response_model=CirculationTrendsResponse)
async def get_circulation_trends(
    days: int = Query(30, ge=7, le=365, description="Number of days for trend analysis"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Get daily circulation trends with checkouts and returns."""

    since = date.today() - timedelta(days=days)

    # Get checkouts by day
    checkout_query = (
        select(
            func.date(Checkout.checked_out_at).label("day"),
            func.count(Checkout.id).label("count"),
        )
        .where(func.date(Checkout.checked_out_at) >= since)
        .group_by(func.date(Checkout.checked_out_at))
    )

    checkout_result = await db.execute(checkout_query)
    checkout_data = {row[0]: row[1] for row in checkout_result.all()}

    # Get returns by day
    return_query = (
        select(
            func.date(Checkout.returned_at).label("day"),
            func.count(Checkout.id).label("count"),
        )
        .where(func.date(Checkout.returned_at) >= since, Checkout.returned_at.isnot(None))
        .group_by(func.date(Checkout.returned_at))
    )

    return_result = await db.execute(return_query)
    return_data = {row[0]: row[1] for row in return_result.all()}

    # Combine data
    data_points = []
    current_date = since
    total_checkouts = 0
    peak_day = None
    peak_count = 0

    while current_date <= date.today():
        checkouts = checkout_data.get(current_date, 0)
        returns = return_data.get(current_date, 0)

        data_points.append(
            TrendDataPoint(
                date=current_date.isoformat(),
                checkouts=checkouts,
                returns=returns,
            )
        )

        total_checkouts += checkouts
        if checkouts > peak_count:
            peak_count = checkouts
            peak_day = current_date.isoformat()

        current_date += timedelta(days=1)

    avg_checkouts = total_checkouts / days if days > 0 else 0

    return CirculationTrendsResponse(
        data=data_points,
        period_days=days,
        avg_checkouts=round(avg_checkouts, 2),
        peak_day=peak_day,
        peak_count=peak_count if peak_count > 0 else None,
    )


@router.get("/analytics/top-readers", response_model=TopReadersResponse)
@limiter.limit("15/hour")
async def get_top_readers(
    request: Request,
    days: int = Query(30, ge=0, le=365, description="Number of days (0 = all time)"),
    limit: int = Query(10, ge=1, le=50, description="Number of readers to return"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Get top readers by reading minutes and books completed.

    Rate Limit: 15 requests per hour (complex window function for streak calculation)
    """

    # Import reading models
    from ...models.reading import ReadingLogEntry, ReadingRegistration

    since = datetime.now(timezone.utc) - timedelta(days=days) if days > 0 else None

    # Build query with JOIN to get user info in a single query (eliminates N+1)
    query = (
        select(
            ReadingRegistration.user_id,
            User.first_name,
            User.last_name,
            User.email,
            func.sum(ReadingLogEntry.minutes_read).label("total_minutes"),
            func.sum(ReadingLogEntry.books_read).label("total_books"),
        )
        .join(ReadingLogEntry, ReadingLogEntry.registration_id == ReadingRegistration.id)
        .join(User, ReadingRegistration.user_id == User.id)
    )

    if since:
        query = query.where(ReadingLogEntry.logged_at >= since)

    query = (
        query.group_by(ReadingRegistration.user_id, User.first_name, User.last_name, User.email)
        .order_by(func.sum(ReadingLogEntry.minutes_read).desc())
        .limit(limit)
    )

    result = await db.execute(query)
    reader_stats = result.all()

    # Get user IDs for batch streak calculation
    user_ids = [row[0] for row in reader_stats if row[0]]

    # Batch calculate reading streaks using SQL window functions
    # This calculates the max consecutive day streak for each user in a single query
    streaks_by_user = {}
    if user_ids:
        from sqlalchemy import text

        # Use raw SQL for window function-based streak calculation
        # This identifies gaps between consecutive reading days and groups them
        streak_sql = text("""
            WITH user_dates AS (
                SELECT DISTINCT
                    rr.user_id,
                    DATE(rle.logged_at) as log_date
                FROM reading_log_entries rle
                JOIN reading_registrations rr ON rle.registration_id = rr.id
                WHERE rr.user_id = ANY(:user_ids)
            ),
            date_groups AS (
                SELECT
                    user_id,
                    log_date,
                    log_date - (ROW_NUMBER() OVER (PARTITION BY user_id ORDER BY log_date))::int AS grp
                FROM user_dates
            ),
            streak_lengths AS (
                SELECT
                    user_id,
                    grp,
                    COUNT(*) as streak_length
                FROM date_groups
                GROUP BY user_id, grp
            )
            SELECT user_id, MAX(streak_length) as max_streak
            FROM streak_lengths
            GROUP BY user_id
        """)

        try:
            streak_result = await db.execute(streak_sql, {"user_ids": user_ids})
            for user_id, max_streak in streak_result.all():
                streaks_by_user[user_id] = int(max_streak) if max_streak else 0
        except Exception as e:  # noqa: BLE001  # streak SQL best-effort — fall back to 0
            logger.warning(f"Failed to calculate reading streaks via SQL: {e}")
            # Fallback: all streaks default to 0

    readers = [
        TopReader(
            user_id=user_id,
            user_name=f"{first_name} {last_name}" if first_name and last_name else email,
            total_minutes=int(total_minutes or 0),
            total_books=int(total_books or 0),
            reading_streak=streaks_by_user.get(user_id, 0),
        )
        for user_id, first_name, last_name, email, total_minutes, total_books in reader_stats
        if user_id
    ]

    # Get total number of readers in period
    total_query = (
        select(func.count(func.distinct(ReadingRegistration.user_id)))
        .select_from(ReadingRegistration)
        .join(ReadingLogEntry, ReadingLogEntry.registration_id == ReadingRegistration.id)
    )
    if since:
        total_query = total_query.where(ReadingLogEntry.logged_at >= since)

    total_result = await db.execute(total_query)
    total_readers = total_result.scalar() or 0

    return TopReadersResponse(
        readers=readers,
        period_days=days,
        total_readers=total_readers,
    )


@router.get("/analytics/drifting-items", response_model=DriftingItemsResponse)
@limiter.limit("15/hour")
async def get_drifting_items(
    request: Request,
    limit: int = Query(20, ge=1, le=100, description="Number of items to return"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Get items in the 'drifting' zone (90-180 days since last checkout).

    Rate Limit: 15 requests per hour (multiple subqueries and complex JOIN operations)
    """

    # Calculate date thresholds
    now = datetime.now(timezone.utc)
    ninety_days_ago = now - timedelta(days=90)
    one_eighty_days_ago = now - timedelta(days=180)

    # Subquery to get last checkout date per item
    last_checkout_subquery = (
        select(Checkout.item_id, func.max(Checkout.checked_out_at).label("last_checkout"))
        .group_by(Checkout.item_id)
        .subquery()
    )

    # Subquery to get copy counts per catalog item (batch instead of N+1)
    copy_count_subquery = (
        select(ItemCopy.catalog_item_id, func.count(ItemCopy.id).label("copy_count"))
        .group_by(ItemCopy.catalog_item_id)
        .subquery()
    )

    # Main query - join all data in a single query
    query = (
        select(
            CatalogItem.id,
            CatalogItem.title,
            CatalogItem.author,
            last_checkout_subquery.c.last_checkout,
            func.coalesce(copy_count_subquery.c.copy_count, 0).label("copy_count"),
        )
        .join(last_checkout_subquery, CatalogItem.id == last_checkout_subquery.c.item_id)
        .outerjoin(copy_count_subquery, CatalogItem.id == copy_count_subquery.c.catalog_item_id)
        .where(
            last_checkout_subquery.c.last_checkout >= one_eighty_days_ago,
            last_checkout_subquery.c.last_checkout < ninety_days_ago,
        )
        .order_by(last_checkout_subquery.c.last_checkout.asc())
        .limit(limit)
    )

    result = await db.execute(query)
    drifting_data = result.all()

    items = [
        DriftingItem(
            catalog_item_id=item_id,
            title=title,
            author=author,
            days_since_checkout=(now - last_checkout).days,
            copy_count=copy_count,
        )
        for item_id, title, author, last_checkout, copy_count in drifting_data
        if last_checkout
    ]

    # Get total drifting count
    total_query = (
        select(func.count(func.distinct(last_checkout_subquery.c.item_id)))
        .select_from(last_checkout_subquery)
        .where(
            last_checkout_subquery.c.last_checkout >= one_eighty_days_ago,
            last_checkout_subquery.c.last_checkout < ninety_days_ago,
        )
    )

    total_result = await db.execute(total_query)
    total_drifting = total_result.scalar() or 0

    return DriftingItemsResponse(
        items=items,
        total_drifting=total_drifting,
    )
