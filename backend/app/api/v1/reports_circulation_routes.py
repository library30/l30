# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Circulation and inventory report routes."""

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal


from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from ...core.cache import get_cached_with_lock, make_cache_key
from ...core.cache_strategies import CacheTTL
from ...core.database import get_db
from ...models.catalog import CatalogItem
from ...models.circulation import Checkout, CheckoutStatus, Hold, HoldStatus
from ...models.fine import Fine, FineStatus
from ...models.inventory import ItemCopy
from ...models.user import User
from ...middleware.pii_filter import pii_filtered
from ...utils.report_export import make_export_response
from .dependencies import require_staff

router = APIRouter()


@router.get("/circulation/daily")
async def get_daily_stats(
    start_date: date | None = Query(
        None, description="Start date (YYYY-MM-DD). Defaults to today."
    ),
    end_date: date | None = Query(None, description="End date (YYYY-MM-DD). Defaults to today."),
    format: str | None = Query(None, description="Export format: csv, excel, pdf (omit for JSON)"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Get today's circulation statistics. Add ?format=csv|excel|pdf to download."""

    report_date = start_date or date.today()
    today_start = datetime.combine(report_date, datetime.min.time())
    today_end = datetime.combine(end_date or report_date, datetime.max.time())

    # Checkouts today
    checkouts_result = await db.execute(
        select(func.count(Checkout.id)).where(
            Checkout.checked_out_at >= today_start, Checkout.checked_out_at <= today_end
        )
    )
    checkouts_today = checkouts_result.scalar() or 0

    # Returns today
    returns_result = await db.execute(
        select(func.count(Checkout.id)).where(
            Checkout.returned_at >= today_start, Checkout.returned_at <= today_end
        )
    )
    returns_today = returns_result.scalar() or 0

    # Active checkouts
    active_result = await db.execute(
        select(func.count(Checkout.id)).where(Checkout.status == CheckoutStatus.active)
    )
    active_checkouts = active_result.scalar() or 0

    # Overdue items
    overdue_result = await db.execute(
        select(func.count(Checkout.id)).where(
            Checkout.status == CheckoutStatus.active,
            Checkout.due_date < datetime.now(timezone.utc),
        )
    )
    overdue_count = overdue_result.scalar() or 0

    # Build data quality warnings
    data_quality = []
    if overdue_count > 0:
        data_quality.append(f"{overdue_count} overdue items need attention.")

    # Get total collection size for ratio check
    collection_result = await db.execute(select(func.count(ItemCopy.id)))
    total_copies = collection_result.scalar() or 0
    if total_copies > 0 and active_checkouts > total_copies * 0.8:
        data_quality.append(
            f"Active checkouts ({active_checkouts}) exceed 80% of collection size ({total_copies}). Verify data accuracy."
        )

    data = {
        "date": date.today().isoformat(),
        "checkouts_today": checkouts_today,
        "returns_today": returns_today,
        "active_checkouts": active_checkouts,
        "overdue_count": overdue_count,
        "data_quality": data_quality,
    }

    if format:
        export = make_export_response(
            data, format, title="Daily Circulation Statistics", filename_prefix="daily_stats"
        )
        if export:
            return export

    return data


@router.get("/circulation/daily-details")
@pii_filtered
async def get_daily_details(
    request: Request,
    date_param: date = Query(..., alias="date", description="Date (YYYY-MM-DD)"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Get detailed checkout/return list for a single day."""
    day_start = datetime.combine(date_param, datetime.min.time())
    day_end = datetime.combine(date_param, datetime.max.time())

    co_query = (
        select(Checkout)
        .where(Checkout.checked_out_at >= day_start, Checkout.checked_out_at <= day_end)
        .options(selectinload(Checkout.user), selectinload(Checkout.item))
    )
    co_result = await db.execute(co_query)
    co_rows = co_result.scalars().all()

    checkouts = [
        {
            "checkout_id": c.id,
            "item_title": c.item.title if c.item else None,
            "item_author": c.item.author if c.item else None,
            "patron_name": c.user.full_name if c.user else None,
            "checked_out_at": c.checked_out_at.isoformat() if c.checked_out_at else None,
        }
        for c in co_rows
    ]

    ret_query = (
        select(Checkout)
        .where(Checkout.returned_at >= day_start, Checkout.returned_at <= day_end)
        .options(selectinload(Checkout.user), selectinload(Checkout.item))
    )
    ret_result = await db.execute(ret_query)
    ret_rows = ret_result.scalars().all()

    returns = [
        {
            "checkout_id": c.id,
            "item_title": c.item.title if c.item else None,
            "item_author": c.item.author if c.item else None,
            "patron_name": c.user.full_name if c.user else None,
            "returned_at": c.returned_at.isoformat() if c.returned_at else None,
        }
        for c in ret_rows
    ]

    patron_ids = {c.user_id for c in co_rows} | {c.user_id for c in ret_rows}

    return {
        "date": date_param.isoformat(),
        "checkouts": checkouts,
        "returns": returns,
        "patron_count": len(patron_ids),
    }


@router.get("/circulation/overdue")
@pii_filtered
async def get_overdue_items(
    request: Request,
    page: int = Query(1, ge=1),
    per_page: int = Query(20, ge=1, le=100),
    min_days_overdue: int | None = Query(None, ge=0, description="Minimum days overdue filter"),
    max_days_overdue: int | None = Query(None, ge=0, description="Maximum days overdue filter"),
    patron_type: str | None = Query(None, description="Filter by patron type (adult, teen, child)"),
    patron_id: int | None = Query(None, description="Filter by specific patron ID"),
    sort_by: str = Query(
        "due_date", description="Sort field: days_overdue, patron_name, due_date, item_title"
    ),
    sort_order: str = Query("asc", description="Sort order: asc or desc"),
    format: str | None = Query(None, description="Export format: csv, excel, pdf (omit for JSON)"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Get list of overdue items with patron contact info, filter and sort options.

    PII fields in the response are automatically scoped by the requesting user's
    role.  Volunteers and patron-level users will see redacted contact details.
    """

    now = datetime.now(timezone.utc)

    # Base query with eager loading of user and item
    query = (
        select(Checkout)
        .where(
            Checkout.status == CheckoutStatus.active,
            Checkout.due_date < now,
        )
        .options(selectinload(Checkout.user), selectinload(Checkout.item))
    )

    # Apply days overdue filters using date math
    if min_days_overdue is not None:
        max_due_date = now - timedelta(days=min_days_overdue)
        query = query.where(Checkout.due_date <= max_due_date)

    if max_days_overdue is not None:
        min_due_date = now - timedelta(days=max_days_overdue)
        query = query.where(Checkout.due_date >= min_due_date)

    # Apply patron type filter
    if patron_type is not None:
        query = query.join(User, Checkout.user_id == User.id).where(User.patron_type == patron_type)

    # Apply patron ID filter
    if patron_id is not None:
        query = query.where(Checkout.user_id == patron_id)

    # Build count query with same filters
    count_query = select(func.count(Checkout.id)).where(
        Checkout.status == CheckoutStatus.active, Checkout.due_date < now
    )
    if min_days_overdue is not None:
        max_due_date = now - timedelta(days=min_days_overdue)
        count_query = count_query.where(Checkout.due_date <= max_due_date)
    if max_days_overdue is not None:
        min_due_date = now - timedelta(days=max_days_overdue)
        count_query = count_query.where(Checkout.due_date >= min_due_date)
    if patron_type is not None:
        count_query = count_query.join(User, Checkout.user_id == User.id).where(
            User.patron_type == patron_type
        )
    if patron_id is not None:
        count_query = count_query.where(Checkout.user_id == patron_id)

    total_result = await db.execute(count_query)
    total = total_result.scalar() or 0

    # Apply sorting
    # Note: days_overdue sort is equivalent to due_date sort (inversely)
    sort_ascending = sort_order.lower() != "desc"
    if sort_by == "days_overdue":
        # More days overdue = older due_date, so invert the sort
        order_col = Checkout.due_date.asc() if not sort_ascending else Checkout.due_date.desc()
        # Actually: days_overdue asc means least overdue first = newest due_date first = due_date desc
        # days_overdue desc means most overdue first = oldest due_date first = due_date asc
        order_col = Checkout.due_date.desc() if sort_ascending else Checkout.due_date.asc()
    elif sort_by == "due_date":
        order_col = Checkout.due_date.asc() if sort_ascending else Checkout.due_date.desc()
    elif sort_by == "patron_name":
        # Join User if not already joined for patron_type filter
        if patron_type is None:
            query = query.join(User, Checkout.user_id == User.id, isouter=True)
        order_col = User.last_name.asc() if sort_ascending else User.last_name.desc()
    elif sort_by == "item_title":
        query = query.join(CatalogItem, Checkout.item_id == CatalogItem.id, isouter=True)
        order_col = CatalogItem.title.asc() if sort_ascending else CatalogItem.title.desc()
    else:
        # Default to due_date
        order_col = Checkout.due_date.asc()

    offset = (page - 1) * per_page
    query = query.offset(offset).limit(per_page).order_by(order_col)

    result = await db.execute(query)
    checkouts = result.scalars().all()

    items = []
    for c in checkouts:
        days_overdue = (now - c.due_date).days if c.due_date else 0
        user = c.user

        # Build full address string if available
        address_parts = []
        if user:
            if user.address_line1:
                address_parts.append(user.address_line1)
            if user.address_line2:
                address_parts.append(user.address_line2)
            city_state_zip = []
            if user.city:
                city_state_zip.append(user.city)
            if user.state:
                city_state_zip.append(user.state)
            if user.zip_code:
                city_state_zip.append(user.zip_code)
            if city_state_zip:
                address_parts.append(", ".join(city_state_zip))

        items.append(
            {
                "checkout_id": c.id,
                "patron_id": user.id if user else None,
                "patron_name": user.full_name if user else None,
                "patron_email": user.email if user else None,
                "patron_phone": user.phone if user else None,
                "patron_address": "\n".join(address_parts) if address_parts else None,
                "patron_library_card": user.library_card if user else None,
                "patron_type": user.patron_type if user else None,
                "notice_preference": str(user.notice_preference)
                if user and user.notice_preference
                else None,
                "item_title": c.item.title if c.item else None,
                "item_author": c.item.author if c.item else None,
                "due_date": c.due_date.isoformat() if c.due_date else None,
                "days_overdue": days_overdue,
                "checked_out_at": c.checked_out_at.isoformat() if c.checked_out_at else None,
            }
        )

    data = {"items": items, "total": total, "page": page}

    if format:
        # Apply PII filtering before exporting to CSV/Excel/PDF so that
        # downloaded files respect the same role-based scoping as JSON.
        from ...core.pii_scope import filter_report_response as _filter

        filtered_for_export, _ = _filter(data, current_user.role)
        export = make_export_response(
            filtered_for_export,
            format,
            title="Overdue Items Report",
            filename_prefix="overdue_items",
        )
        if export:
            return export

    return data


@router.get("/circulation/popular")
async def get_popular_items(
    days: int = Query(30, ge=1, le=365),
    limit: int = Query(10, ge=1, le=50),
    start_date: date | None = Query(None, description="Start date (YYYY-MM-DD). Overrides days."),
    end_date: date | None = Query(None, description="End date (YYYY-MM-DD). Defaults to today."),
    format: str | None = Query(None, description="Export format: csv, excel, pdf (omit for JSON)"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Get most popular items by checkout count"""

    async def _fetch_popular():
        if start_date:
            since = datetime.combine(start_date, datetime.min.time(), tzinfo=timezone.utc)
        else:
            since = datetime.now(timezone.utc) - timedelta(days=days)

        until = (
            datetime.combine(end_date, datetime.max.time(), tzinfo=timezone.utc)
            if end_date
            else None
        )
        conditions = [Checkout.checked_out_at >= since]
        if until:
            conditions.append(Checkout.checked_out_at <= until)

        query = (
            select(Checkout.item_id, func.count(Checkout.id).label("checkout_count"))
            .where(*conditions)
            .group_by(Checkout.item_id)
            .order_by(func.count(Checkout.id).desc())
            .limit(limit)
        )

        result = await db.execute(query)
        popular = result.all()

        # Collect item IDs and counts
        item_ids = [item_id for item_id, _ in popular if item_id]
        counts = {item_id: count for item_id, count in popular if item_id}

        if not item_ids:
            return {"period_days": days, "items": []}

        # Fetch all catalog items in a single query (fixes N+1)
        cat_result = await db.execute(select(CatalogItem).where(CatalogItem.id.in_(item_ids)))
        catalog_items = {item.id: item for item in cat_result.scalars().all()}

        # Build response preserving order from checkout counts
        items = []
        for item_id in item_ids:
            if item_id in catalog_items:
                cat_item = catalog_items[item_id]
                items.append(
                    {
                        "catalog_item_id": item_id,
                        "title": cat_item.title,
                        "author": cat_item.author,
                        "item_type": cat_item.item_type,
                        "checkout_count": counts[item_id],
                    }
                )

        return {"period_days": days, "items": items}

    cache_key = make_cache_key(
        "l30:report:popular",
        days=days,
        limit=limit,
        start_date=str(start_date),
        end_date=str(end_date),
    )
    data = await get_cached_with_lock(cache_key, _fetch_popular, ttl_seconds=CacheTTL.WARM)

    if format:
        export = make_export_response(
            data, format, title="Popular Items Report", filename_prefix="popular_items"
        )
        if export:
            return export

    return data


@router.get("/circulation/holds")
async def get_hold_stats(
    format: str | None = Query(None, description="Export format: csv, excel, pdf (omit for JSON)"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Get hold queue statistics. Add ?format=csv|excel|pdf to download."""

    # Pending holds
    pending_result = await db.execute(
        select(func.count(Hold.id)).where(Hold.status == HoldStatus.pending)
    )
    pending = pending_result.scalar() or 0

    # Ready holds
    ready_result = await db.execute(
        select(func.count(Hold.id)).where(Hold.status == HoldStatus.ready)
    )
    ready = ready_result.scalar() or 0

    # Average wait time - Note: fulfilled_at and placed_at columns don't exist in Hold model
    # Using created_at as a placeholder for now, this needs proper migration to add these fields
    # thirty_days_ago = datetime.now(timezone.utc) - timedelta(days=30)
    # Commenting out until fulfilled_at and placed_at columns are added to Hold model
    # avg_wait_result = await db.execute(
    #     select(func.avg(
    #         func.extract('epoch', Hold.fulfilled_at - Hold.created_at) / 86400
    #     )).where(
    #         Hold.status == HoldStatus.fulfilled,
    #         Hold.fulfilled_at >= thirty_days_ago
    #     )
    # )
    # avg_wait_days = avg_wait_result.scalar()
    avg_wait_days = None  # Temporarily disabled until migration adds fulfilled_at field

    data = {
        "pending_holds": pending,
        "ready_for_pickup": ready,
        "avg_wait_days": round(float(avg_wait_days), 1) if avg_wait_days else None,
    }

    if format:
        export = make_export_response(
            data, format, title="Hold Queue Statistics", filename_prefix="hold_stats"
        )
        if export:
            return export

    return data


@router.get("/circulation/fines")
async def get_fine_stats(
    start_date: date | None = Query(
        None, description="Start date (YYYY-MM-DD). Defaults to first of month."
    ),
    end_date: date | None = Query(None, description="End date (YYYY-MM-DD). Defaults to today."),
    format: str | None = Query(None, description="Export format: csv, excel, pdf (omit for JSON)"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Get fine collection statistics. Add ?format=csv|excel|pdf to download."""

    period_start = (
        datetime.combine(start_date, datetime.min.time())
        if start_date
        else datetime.combine(date.today().replace(day=1), datetime.min.time())
    )
    period_end = datetime.combine(end_date, datetime.max.time()) if end_date else None

    # Outstanding fines
    outstanding_result = await db.execute(
        select(func.sum(Fine.amount)).where(Fine.status == FineStatus.unpaid)
    )
    outstanding = outstanding_result.scalar() or Decimal("0.00")

    # Paid in period
    paid_q = select(func.sum(Fine.amount)).where(
        Fine.status == FineStatus.paid,
        Fine.paid_at >= period_start,
    )
    if period_end:
        paid_q = paid_q.where(Fine.paid_at <= period_end)
    paid_result = await db.execute(paid_q)
    paid_this_month = paid_result.scalar() or Decimal("0.00")

    # Waived in period
    waived_q = select(func.sum(Fine.amount)).where(
        Fine.status == FineStatus.waived,
        Fine.waived_at >= period_start,
    )
    if period_end:
        waived_q = waived_q.where(Fine.waived_at <= period_end)
    waived_result = await db.execute(waived_q)
    waived_this_month = waived_result.scalar() or Decimal("0.00")

    # Count of patrons with fines
    patrons_with_fines_result = await db.execute(
        select(func.count(func.distinct(Fine.user_id))).where(Fine.status == FineStatus.unpaid)
    )
    patrons_with_fines = patrons_with_fines_result.scalar() or 0

    data = {
        "outstanding_total": float(outstanding),
        "paid_this_month": float(paid_this_month),
        "waived_this_month": float(waived_this_month),
        "patrons_with_fines": patrons_with_fines,
    }

    if format:
        export = make_export_response(
            data, format, title="Fine Collection Statistics", filename_prefix="fine_stats"
        )
        if export:
            return export

    return data


@router.get("/circulation/trends")
async def get_circulation_trends(
    days: int = Query(30, ge=7, le=365),
    start_date: date | None = Query(None, description="Start date (YYYY-MM-DD). Overrides days."),
    end_date: date | None = Query(None, description="End date (YYYY-MM-DD). Defaults to today."),
    granularity: str = Query(
        "daily", description="Time granularity: hourly, daily, weekly, monthly"
    ),
    format: str | None = Query(None, description="Export format: csv, excel, pdf (omit for JSON)"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Get checkout trends at configurable granularity. Add ?format=csv|excel|pdf to download."""

    if granularity not in ("hourly", "daily", "weekly", "monthly"):
        granularity = "daily"

    since = start_date if start_date else date.today() - timedelta(days=days)
    until = end_date or date.today()
    since_dt = datetime.combine(since, datetime.min.time(), tzinfo=timezone.utc)
    until_dt = datetime.combine(until + timedelta(days=1), datetime.min.time(), tzinfo=timezone.utc)

    if granularity == "hourly":
        bucket = func.date_trunc("hour", Checkout.checked_out_at)
    elif granularity == "weekly":
        bucket = func.date_trunc("week", Checkout.checked_out_at)
    elif granularity == "monthly":
        bucket = func.date_trunc("month", Checkout.checked_out_at)
    else:
        bucket = func.date(Checkout.checked_out_at)

    query = (
        select(bucket.label("bucket"), func.count(Checkout.id).label("count"))
        .where(Checkout.checked_out_at >= since_dt, Checkout.checked_out_at < until_dt)
        .group_by(bucket)
        .order_by(bucket)
    )

    result = await db.execute(query)
    rows = result.all()

    data_points = []
    for bucket_val, count in rows:
        label = bucket_val.isoformat() if hasattr(bucket_val, "isoformat") else str(bucket_val)
        data_points.append({"date": label, "checkouts": count})

    data = {"period_days": days, "granularity": granularity, "data": data_points}

    if format:
        export = make_export_response(
            data, format, title="Circulation Trends", filename_prefix="circulation_trends"
        )
        if export:
            return export

    return data


@router.get("/inventory/summary")
async def get_inventory_summary(
    format: str | None = Query(None, description="Export format: csv, excel, pdf (omit for JSON)"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Get inventory summary statistics. Add ?format=csv|excel|pdf to download."""

    # Total copies
    total_result = await db.execute(select(func.count(ItemCopy.id)))
    total_copies = total_result.scalar() or 0

    # By condition
    condition_result = await db.execute(
        select(ItemCopy.condition, func.count(ItemCopy.id)).group_by(ItemCopy.condition)
    )
    by_condition = {row[0]: row[1] for row in condition_result.all()}

    # Total catalog items
    catalog_result = await db.execute(select(func.count(CatalogItem.id)))
    total_titles = catalog_result.scalar() or 0

    data = {
        "total_copies": total_copies,
        "total_titles": total_titles,
        "by_condition": by_condition,
    }

    if format:
        export = make_export_response(
            data, format, title="Inventory Summary", filename_prefix="inventory_summary"
        )
        if export:
            return export

    return data
