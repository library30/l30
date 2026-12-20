# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""
Staff - Patron Core Operations API Endpoints

This module provides endpoints for:
- Patron listing and search (with advanced filters)
- Patron details view
- Patron profile updates
- Patron context card (for card scanning)
- Patron statistics (dashboard)
"""

import contextlib
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from difflib import SequenceMatcher
from enum import StrEnum
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from ....core.database import get_db
from ....core.pii_scope import filter_patron_data
from ....middleware.pii_filter import pii_filtered
from ....models.circulation import Checkout, CheckoutStatus, Hold, HoldStatus
from ....models.fine import Fine, FineStatus
from ....models.user import (
    User,
    UserRole,
    PatronStatus,
    name_blind_hash,
    email_blind_hash,
)
from ....schemas.user import UserResponse
from ..dependencies import require_staff
from ....services.reports.cache_invalidator import invalidate_patron_reports


from typing import List  # noqa: F401  (added by staff-main split)
from ....models.patron_communication import MessageChannel, MessageStatus, PatronMessage  # noqa: F401
from .patrons_schemas import (
    AtRiskCounts,
    AtRiskPatron,
    CardStatusFilter,
    ExpiringCardsCounts,
    OverdueFilter,
    PatronStatisticsResponse,
)


def _cardholder_filter():
    return or_(User.role == UserRole.PATRON, User.library_card.isnot(None))


from .patron_ops_helpers import (
    _build_patron_search_filter,
    _card_status_clause,
    _card_status_today_bounds,
)
from .patron_ops_export_routes import router as export_router
from .patron_ops_detail_routes import router as detail_router
from .patron_ops_onboarding_routes import router as onboarding_router
from .patron_ops_status_routes import router as status_router
from .patron_ops_profile_routes import router as profile_router

router = APIRouter(prefix="/staff/patrons", tags=["staff-patron-operations"])


# =============================================================================
# Pydantic Schemas
# =============================================================================


class PatronListResponse(BaseModel):
    patrons: list[UserResponse]
    total_count: int


class PatronSortField(StrEnum):
    name = "name"
    member_date = "member_date"
    fines_balance = "fines_balance"
    checkout_count = "checkout_count"


class SortDirection(StrEnum):
    asc = "asc"
    desc = "desc"


class OverdueFilter(StrEnum):
    all = "all"
    has_overdue = "has_overdue"
    no_overdue = "no_overdue"


class AtRiskCounts(BaseModel):
    patrons_with_many_overdue: int = 0  # 3+ overdue items
    patrons_with_high_fines: int = 0  # Fines over $25
    inactive_patrons: int = 0  # No activity in 90+ days


class AtRiskPatron(BaseModel):
    id: int
    first_name: str
    last_name: str
    email: str
    library_card: str | None = None
    overdue_count: int = 0
    fines_balance: Decimal = Decimal("0.00")
    last_activity_date: datetime | None = None


class PatronStatisticsResponse(BaseModel):
    total_patrons: int
    active_patrons: int
    blocked_patrons: int
    new_this_week: int
    new_this_month: int
    total_fines_outstanding: Decimal
    total_overdue_items: int
    at_risk_counts: AtRiskCounts
    expiring_cards_counts: ExpiringCardsCounts = ExpiringCardsCounts()
    # Lists of at-risk patrons (limited to top 10 each)
    patrons_with_many_overdue: list[AtRiskPatron] = []
    patrons_with_high_fines: list[AtRiskPatron] = []
    inactive_patrons: list[AtRiskPatron] = []


# =============================================================================
# Patron Management Endpoints
# =============================================================================


@router.get("", response_model=PatronListResponse)
@pii_filtered
async def list_patrons(
    search: Optional[str] = Query(None, description="Search by name, email, or card number"),
    is_active: Optional[bool] = Query(None, description="Filter by active status"),
    # Advanced filters
    member_since_from: Optional[date] = Query(
        None, description="Filter patrons who joined on or after this date"
    ),
    member_since_to: Optional[date] = Query(
        None, description="Filter patrons who joined on or before this date"
    ),
    fines_min: Optional[float] = Query(None, ge=0, description="Minimum fines balance"),
    fines_max: Optional[float] = Query(None, ge=0, description="Maximum fines balance"),
    checkout_count_min: Optional[int] = Query(
        None, ge=0, description="Minimum total checkout count"
    ),
    has_overdue: Optional[OverdueFilter] = Query(
        None, description="Filter by overdue items status"
    ),
    card_status: CardStatusFilter = Query(
        CardStatusFilter.any,
        alias="cardStatus",
        description=(
            "Filter by library-card expiration status. "
            "Bands are nested: expiring_90d includes the expiring_30d window. "
            "`active` includes patrons with no expiry set (NULL). "
            "All comparisons in UTC."
        ),
    ),
    # Sorting
    sort_by: PatronSortField = Query(PatronSortField.name, description="Field to sort by"),
    sort_direction: SortDirection = Query(SortDirection.asc, description="Sort direction"),
    # Pagination
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    current_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """
    Search and list all patrons with advanced filtering and sorting.

    Supports:
    - Text search by name, email, or library card
    - Date range filter for membership date
    - Fines balance range filter
    - Minimum checkout count filter
    - Overdue items filter
    - Multiple sort options with direction control
    """
    # Base query for patrons
    query = select(User).where(_cardholder_filter())
    count_query = select(func.count(User.id)).where(_cardholder_filter())

    # Text search filter
    normalized_search = search.strip() if search else None

    if normalized_search:
        search_filter = _build_patron_search_filter(normalized_search)
        query = query.where(search_filter)
        count_query = count_query.where(search_filter)

    # Active status filter
    if is_active is not None:
        query = query.where(User.is_active == is_active)
        count_query = count_query.where(User.is_active == is_active)

    # Card-status (expiration band) filter
    card_status_clause = _card_status_clause(card_status)
    if card_status_clause is not None:
        query = query.where(card_status_clause)
        count_query = count_query.where(card_status_clause)

    # Member since date range filter
    if member_since_from:
        query = query.where(
            User.created_at >= datetime.combine(member_since_from, datetime.min.time())
        )
        count_query = count_query.where(
            User.created_at >= datetime.combine(member_since_from, datetime.min.time())
        )

    if member_since_to:
        query = query.where(
            User.created_at <= datetime.combine(member_since_to, datetime.max.time())
        )
        count_query = count_query.where(
            User.created_at <= datetime.combine(member_since_to, datetime.max.time())
        )

    # Fines balance range filter - requires subquery for computed field
    if fines_min is not None or fines_max is not None:
        # Subquery to calculate fines balance
        fines_subquery = (
            select(
                Fine.user_id,
                func.coalesce(func.sum(Fine.amount - Fine.amount_paid), Decimal("0.00")).label(
                    "fines_balance"
                ),
            )
            .where(Fine.status.in_([FineStatus.unpaid, FineStatus.partial]))
            .group_by(Fine.user_id)
            .subquery()
        )

        query = query.outerjoin(fines_subquery, User.id == fines_subquery.c.user_id)
        count_query_base = (
            select(func.count(User.id))
            .where(_cardholder_filter())
            .outerjoin(fines_subquery, User.id == fines_subquery.c.user_id)
        )

        if fines_min is not None:
            fines_min_decimal = Decimal(str(fines_min))
            query = query.where(
                func.coalesce(fines_subquery.c.fines_balance, Decimal("0.00")) >= fines_min_decimal
            )
            count_query = count_query_base.where(
                func.coalesce(fines_subquery.c.fines_balance, Decimal("0.00")) >= fines_min_decimal
            )

        if fines_max is not None:
            fines_max_decimal = Decimal(str(fines_max))
            query = query.where(
                func.coalesce(fines_subquery.c.fines_balance, Decimal("0.00")) <= fines_max_decimal
            )
            if fines_min is not None:
                count_query = count_query.where(
                    func.coalesce(fines_subquery.c.fines_balance, Decimal("0.00"))
                    <= fines_max_decimal
                )
            else:
                count_query = count_query_base.where(
                    func.coalesce(fines_subquery.c.fines_balance, Decimal("0.00"))
                    <= fines_max_decimal
                )

    # Checkout count threshold filter - requires subquery
    if checkout_count_min is not None:
        checkout_subquery = (
            select(Checkout.user_id, func.count(Checkout.id).label("total_checkouts"))
            .group_by(Checkout.user_id)
            .subquery()
        )

        query = query.outerjoin(checkout_subquery, User.id == checkout_subquery.c.user_id)
        query = query.where(
            func.coalesce(checkout_subquery.c.total_checkouts, 0) >= checkout_count_min
        )

        count_query = (
            select(func.count(User.id))
            .where(_cardholder_filter())
            .outerjoin(checkout_subquery, User.id == checkout_subquery.c.user_id)
            .where(func.coalesce(checkout_subquery.c.total_checkouts, 0) >= checkout_count_min)
        )

    # Overdue items filter
    if has_overdue and has_overdue != OverdueFilter.all:
        overdue_subquery = (
            select(Checkout.user_id)
            .where(and_(Checkout.status == CheckoutStatus.overdue, Checkout.returned_at.is_(None)))
            .distinct()
            .subquery()
        )

        if has_overdue == OverdueFilter.has_overdue:
            query = query.where(User.id.in_(select(overdue_subquery.c.user_id)))
            count_query = (
                select(func.count(User.id))
                .where(_cardholder_filter())
                .where(User.id.in_(select(overdue_subquery.c.user_id)))
            )
        elif has_overdue == OverdueFilter.no_overdue:
            query = query.where(User.id.notin_(select(overdue_subquery.c.user_id)))
            count_query = (
                select(func.count(User.id))
                .where(_cardholder_filter())
                .where(User.id.notin_(select(overdue_subquery.c.user_id)))
            )

    # Apply sorting
    sort_name_app_side = False
    if sort_by == PatronSortField.name:
        # Names are encrypted: DB order_by would sort ciphertext. Paginate on a
        # stable id order and sort the returned PAGE app-side by decrypted name.
        # This means name-sort is per-page (global cross-page order shifts).
        sort_name_app_side = True
        query = query.order_by(User.id.asc())
    elif sort_by == PatronSortField.member_date:
        if sort_direction == SortDirection.asc:
            query = query.order_by(User.created_at.asc())
        else:
            query = query.order_by(User.created_at.desc())
    elif sort_by == PatronSortField.fines_balance:
        # For fines sorting, we need the fines subquery if not already joined
        if fines_min is None and fines_max is None:
            fines_sort_subquery = (
                select(
                    Fine.user_id,
                    func.coalesce(func.sum(Fine.amount - Fine.amount_paid), Decimal("0.00")).label(
                        "fines_balance"
                    ),
                )
                .where(Fine.status.in_([FineStatus.unpaid, FineStatus.partial]))
                .group_by(Fine.user_id)
                .subquery()
            )
            query = query.outerjoin(fines_sort_subquery, User.id == fines_sort_subquery.c.user_id)
            fines_col = func.coalesce(fines_sort_subquery.c.fines_balance, Decimal("0.00"))
        else:
            fines_col = func.coalesce(fines_subquery.c.fines_balance, Decimal("0.00"))

        if sort_direction == SortDirection.asc:
            query = query.order_by(fines_col.asc())
        else:
            query = query.order_by(fines_col.desc())
    elif sort_by == PatronSortField.checkout_count:
        # For checkout count sorting, we need the checkout subquery if not already joined
        if checkout_count_min is None:
            checkout_sort_subquery = (
                select(Checkout.user_id, func.count(Checkout.id).label("total_checkouts"))
                .group_by(Checkout.user_id)
                .subquery()
            )
            query = query.outerjoin(
                checkout_sort_subquery, User.id == checkout_sort_subquery.c.user_id
            )
            checkout_col = func.coalesce(checkout_sort_subquery.c.total_checkouts, 0)
        else:
            checkout_col = func.coalesce(checkout_subquery.c.total_checkouts, 0)

        if sort_direction == SortDirection.asc:
            query = query.order_by(checkout_col.asc())
        else:
            query = query.order_by(checkout_col.desc())

    # Execute count query
    total_result = await db.execute(count_query)
    total_count = total_result.scalar() or 0

    # Execute main query with pagination
    result = await db.execute(query.offset(offset).limit(limit))
    patrons = list(result.scalars().all())

    if sort_name_app_side:
        patrons.sort(
            key=lambda p: ((p.last_name or "").lower(), (p.first_name or "").lower()),
            reverse=(sort_direction == SortDirection.desc),
        )

    # Fuzzy fallback for minor misspellings in names when normal search has no results.
    if not patrons and normalized_search and len(normalized_search) >= 3:
        fuzzy_base_query = select(User).where(_cardholder_filter())
        if is_active is not None:
            fuzzy_base_query = fuzzy_base_query.where(User.is_active == is_active)
        if card_status_clause is not None:
            fuzzy_base_query = fuzzy_base_query.where(card_status_clause)

        # Names are encrypted: prefilter fuzzy candidates by last-name first-char
        # via the prefix blind index (first_name has no prefix index, so
        # first-name-only misspellings narrow slightly — acceptable for a
        # best-effort fuzzy fallback).
        first_char_hash = name_blind_hash(normalized_search[0].lower())
        candidate_query = fuzzy_base_query.where(
            User.last_name_prefix_hash.op("?")(first_char_hash)
        ).limit(50)

        candidate_result = await db.execute(candidate_query)
        candidates = candidate_result.scalars().all()

        fuzzy_matches = []
        for candidate in candidates:
            full_name = f"{candidate.first_name} {candidate.last_name}".lower()
            first_ratio = SequenceMatcher(
                None, normalized_search.lower(), candidate.first_name.lower()
            ).ratio()
            last_ratio = SequenceMatcher(
                None, normalized_search.lower(), candidate.last_name.lower()
            ).ratio()
            full_ratio = SequenceMatcher(None, normalized_search.lower(), full_name).ratio()
            score = max(first_ratio, last_ratio, full_ratio)
            if score >= 0.72:
                fuzzy_matches.append((score, candidate))

        fuzzy_matches.sort(key=lambda item: item[0], reverse=True)
        fuzzy_patrons = [candidate for _, candidate in fuzzy_matches]
        total_count = len(fuzzy_patrons)
        patrons = fuzzy_patrons[offset : offset + limit]

    # Fetch aggregated counts for the current page in three constant queries
    # (one each for checkouts, holds, fines) keyed on the page patron ids.
    # Mirrors the filter conditions in patron_context_service so list numbers
    # agree with the detail page.
    page_ids = [p.id for p in patrons]
    checkout_counts: dict[int, int] = {}
    hold_counts: dict[int, int] = {}
    fines_balances: dict[int, Decimal] = {}

    if page_ids:
        co_rows = await db.execute(
            select(Checkout.user_id, func.count(Checkout.id).label("n"))
            .where(
                Checkout.user_id.in_(page_ids),
                Checkout.status.in_([CheckoutStatus.active, CheckoutStatus.overdue]),
            )
            .group_by(Checkout.user_id)
        )
        checkout_counts = {uid: n for uid, n in co_rows.all()}

        hold_rows = await db.execute(
            select(Hold.user_id, func.count(Hold.id).label("n"))
            .where(
                Hold.user_id.in_(page_ids),
                Hold.status.in_([HoldStatus.pending, HoldStatus.ready]),
            )
            .group_by(Hold.user_id)
        )
        hold_counts = {uid: n for uid, n in hold_rows.all()}

        fine_rows = await db.execute(
            select(
                Fine.user_id,
                func.coalesce(func.sum(Fine.amount - Fine.amount_paid), Decimal("0.00")).label(
                    "balance"
                ),
            )
            .where(
                Fine.user_id.in_(page_ids),
                Fine.status.in_([FineStatus.unpaid, FineStatus.partial]),
            )
            .group_by(Fine.user_id)
        )
        fines_balances = {uid: bal for uid, bal in fine_rows.all()}

    # Apply PII masking based on requesting user's role
    filtered_patrons = []
    for p in patrons:
        patron_dict = UserResponse.model_validate(p).model_dump(mode="json")
        patron_dict["current_checkouts"] = checkout_counts.get(p.id, 0)
        patron_dict["current_holds"] = hold_counts.get(p.id, 0)
        patron_dict["fines_balance"] = float(fines_balances.get(p.id, Decimal("0.00")))
        filtered_patrons.append(filter_patron_data(patron_dict, current_user.role))

    return {"patrons": filtered_patrons, "total_count": total_count}


# =============================================================================
# Literal-prefix routes (declared before /{patron_id} so FastAPI matches them
# verbatim instead of trying to parse the literal segment as an int patron_id)
# =============================================================================


@router.get("/statistics", response_model=PatronStatisticsResponse)
async def get_patron_statistics(
    range_start: Optional[date] = Query(
        None,
        description="Anchor date for new_this_week/new_this_month counts. "
        "Both range_start and range_end must be provided together. "
        "When omitted, behavior is relative to now (this week / this month).",
    ),
    range_end: Optional[date] = Query(
        None,
        description="End-of-range anchor (inclusive). See range_start.",
    ),
    staff_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """Get aggregated patron statistics for the dashboard."""
    if (range_start is None) != (range_end is None):
        raise HTTPException(
            status_code=400,
            detail="range_start and range_end must be provided together",
        )
    if range_start is not None and range_end is not None and range_start > range_end:
        raise HTTPException(
            status_code=400,
            detail="range_start must be on or before range_end",
        )

    now = datetime.now(timezone.utc)
    if range_end is not None:
        anchor = datetime.combine(range_end, datetime.max.time(), tzinfo=timezone.utc)
    else:
        anchor = now
    week_ago = anchor - timedelta(days=7)
    month_ago = anchor - timedelta(days=30)
    ninety_days_ago = now - timedelta(days=90)

    if range_start is not None:
        range_floor = datetime.combine(range_start, datetime.min.time(), tzinfo=timezone.utc)
        if week_ago < range_floor:
            week_ago = range_floor
        if month_ago < range_floor:
            month_ago = range_floor

    total_result = await db.execute(select(func.count(User.id)).where(User.role == UserRole.PATRON))
    total_patrons = total_result.scalar() or 0

    active_result = await db.execute(
        select(func.count(User.id)).where(User.role == UserRole.PATRON, User.is_active == True)
    )
    active_patrons = active_result.scalar() or 0
    blocked_patrons = total_patrons - active_patrons

    new_week_result = await db.execute(
        select(func.count(User.id)).where(
            User.role == UserRole.PATRON,
            User.created_at >= week_ago,
            User.created_at <= anchor,
        )
    )
    new_this_week = new_week_result.scalar() or 0

    new_month_result = await db.execute(
        select(func.count(User.id)).where(
            User.role == UserRole.PATRON,
            User.created_at >= month_ago,
            User.created_at <= anchor,
        )
    )
    new_this_month = new_month_result.scalar() or 0

    fines_result = await db.execute(
        select(func.coalesce(func.sum(Fine.amount - Fine.amount_paid), Decimal("0.00"))).where(
            Fine.status.in_([FineStatus.unpaid, FineStatus.partial])
        )
    )
    total_fines_outstanding = fines_result.scalar() or Decimal("0.00")

    overdue_result = await db.execute(
        select(func.count(Checkout.id)).where(
            Checkout.status == CheckoutStatus.overdue, Checkout.returned_at.is_(None)
        )
    )
    total_overdue_items = overdue_result.scalar() or 0

    overdue_subquery = (
        select(Checkout.user_id, func.count(Checkout.id).label("overdue_count"))
        .where(Checkout.status == CheckoutStatus.overdue, Checkout.returned_at.is_(None))
        .group_by(Checkout.user_id)
        .having(func.count(Checkout.id) >= 3)
        .subquery()
    )

    many_overdue_result = await db.execute(
        select(User, overdue_subquery.c.overdue_count)
        .join(overdue_subquery, User.id == overdue_subquery.c.user_id)
        .where(User.role == UserRole.PATRON)
        .order_by(overdue_subquery.c.overdue_count.desc())
        .limit(10)
    )
    patrons_with_many_overdue_rows = many_overdue_result.all()

    many_overdue_count_result = await db.execute(select(func.count()).select_from(overdue_subquery))
    patrons_with_many_overdue_count = many_overdue_count_result.scalar() or 0

    high_fines_subquery = (
        select(Fine.user_id, func.sum(Fine.amount - Fine.amount_paid).label("fines_balance"))
        .where(Fine.status.in_([FineStatus.unpaid, FineStatus.partial]))
        .group_by(Fine.user_id)
        .having(func.sum(Fine.amount - Fine.amount_paid) > Decimal("25.00"))
        .subquery()
    )

    high_fines_result = await db.execute(
        select(User, high_fines_subquery.c.fines_balance)
        .join(high_fines_subquery, User.id == high_fines_subquery.c.user_id)
        .where(User.role == UserRole.PATRON)
        .order_by(high_fines_subquery.c.fines_balance.desc())
        .limit(10)
    )
    patrons_with_high_fines_rows = high_fines_result.all()

    high_fines_count_result = await db.execute(
        select(func.count()).select_from(high_fines_subquery)
    )
    patrons_with_high_fines_count = high_fines_count_result.scalar() or 0

    last_activity_expr = func.coalesce(User.last_activity_at, User.created_at)

    inactive_result = await db.execute(
        select(User, last_activity_expr.label("last_activity"))
        .where(
            User.role == UserRole.PATRON,
            User.is_active == True,
            last_activity_expr < ninety_days_ago,
        )
        .order_by(last_activity_expr.asc())
        .limit(10)
    )
    inactive_patrons_rows = inactive_result.all()

    inactive_count_result = await db.execute(
        select(func.count(User.id)).where(
            User.role == UserRole.PATRON,
            User.is_active == True,
            last_activity_expr < ninety_days_ago,
        )
    )
    inactive_patrons_count = inactive_count_result.scalar() or 0

    # Card-expiration band counts for the dashboard tile. Bands are nested:
    # a card expiring in 15d is in both expiring_within_30d and expiring_within_90d.
    today_start, plus_30d_end, plus_90d_end = _card_status_today_bounds(now)
    cardholder_filter = _cardholder_filter()

    expiring_30d_count_result = await db.execute(
        select(func.count(User.id)).where(
            cardholder_filter,
            User.card_expires_at.isnot(None),
            User.card_expires_at >= today_start,
            User.card_expires_at <= plus_30d_end,
        )
    )
    expiring_within_30d = expiring_30d_count_result.scalar() or 0

    expiring_90d_count_result = await db.execute(
        select(func.count(User.id)).where(
            cardholder_filter,
            User.card_expires_at.isnot(None),
            User.card_expires_at >= today_start,
            User.card_expires_at <= plus_90d_end,
        )
    )
    expiring_within_90d = expiring_90d_count_result.scalar() or 0

    expired_count_result = await db.execute(
        select(func.count(User.id)).where(
            cardholder_filter,
            User.card_expires_at.isnot(None),
            User.card_expires_at < today_start,
        )
    )
    expired_count = expired_count_result.scalar() or 0

    return PatronStatisticsResponse(
        total_patrons=total_patrons,
        active_patrons=active_patrons,
        blocked_patrons=blocked_patrons,
        new_this_week=new_this_week,
        new_this_month=new_this_month,
        total_fines_outstanding=total_fines_outstanding,
        total_overdue_items=total_overdue_items,
        at_risk_counts=AtRiskCounts(
            patrons_with_many_overdue=patrons_with_many_overdue_count,
            patrons_with_high_fines=patrons_with_high_fines_count,
            inactive_patrons=inactive_patrons_count,
        ),
        expiring_cards_counts=ExpiringCardsCounts(
            expiring_within_30d=expiring_within_30d,
            expiring_within_90d=expiring_within_90d,
            expired=expired_count,
        ),
        patrons_with_many_overdue=[
            AtRiskPatron(
                id=patron.id,
                first_name=patron.first_name,
                last_name=patron.last_name,
                email=patron.email,
                library_card=patron.library_card,
                overdue_count=overdue_count,
            )
            for patron, overdue_count in patrons_with_many_overdue_rows
        ],
        patrons_with_high_fines=[
            AtRiskPatron(
                id=patron.id,
                first_name=patron.first_name,
                last_name=patron.last_name,
                email=patron.email,
                library_card=patron.library_card,
                fines_balance=fines_balance or Decimal("0.00"),
            )
            for patron, fines_balance in patrons_with_high_fines_rows
        ],
        inactive_patrons=[
            AtRiskPatron(
                id=patron.id,
                first_name=patron.first_name,
                last_name=patron.last_name,
                email=patron.email,
                library_card=patron.library_card,
                last_activity_date=last_activity,
            )
            for patron, last_activity in inactive_patrons_rows
        ],
    )


# =============================================================================
# Staff: Register New Patron (in-person walk-in registration)
# =============================================================================


class StaffCreatePatronRequest(BaseModel):
    first_name: str = Field(..., min_length=1, max_length=100)
    last_name: str = Field(..., min_length=1, max_length=100)
    email: Optional[str] = Field(None, max_length=255)
    phone: Optional[str] = Field(None, max_length=50)
    address: Optional[str] = Field(None, max_length=500)


class StaffCreatePatronResponse(BaseModel):
    id: int
    first_name: str
    last_name: str
    email: str
    library_card: str
    temporary_password: str


def _generate_temp_credential() -> str:
    import secrets

    words = (
        "Heron",
        "Maple",
        "River",
        "Cedar",
        "Willow",
        "Robin",
        "Sparrow",
        "Birch",
        "Otter",
        "Falcon",
        "Aspen",
        "Pine",
        "Lark",
        "Ember",
        "Hazel",
        "Quill",
        "Sage",
        "Coral",
        "Dune",
        "Fern",
    )
    w1 = secrets.choice(words)
    w2 = secrets.choice(words)
    digits = "".join(str(secrets.randbelow(10)) for _ in range(4))
    return f"{w1}-{digits}-{w2}"


async def _generate_unique_library_card(db: AsyncSession) -> str:
    from ....core.security import generate_library_card

    for _ in range(8):
        candidate = generate_library_card()
        existing = await db.execute(select(User.id).where(User.library_card == candidate))
        if existing.scalar_one_or_none() is None:
            return candidate
    raise HTTPException(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        detail="Could not allocate a unique library card. Try again.",
    )


@router.post(
    "",
    response_model=StaffCreatePatronResponse,
    status_code=status.HTTP_201_CREATED,
)
async def staff_create_patron(
    payload: StaffCreatePatronRequest,
    staff_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """Staff endpoint: register a new patron in person.

    Generates a library card and a one-time temporary credential that is
    returned in the response only (never stored in plaintext). Staff hand
    the credential to the patron physically. No email verification or
    welcome email is sent automatically.
    """
    from ....core.security import hash_password_async
    from ....models.audit_log import AuditAction, AuditLog

    submitted_email = payload.email.strip().lower() if payload.email else None
    if submitted_email == "":
        submitted_email = None

    if submitted_email:
        existing = await db.execute(
            select(User.id).where(User.email_hash == email_blind_hash(submitted_email))
        )
        if existing.scalar_one_or_none() is not None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="A patron with that email already exists.",
            )
        email_for_record = submitted_email
        email_verified = False
    else:
        import secrets as _secrets

        email_for_record = f"walkin+{_secrets.token_hex(6)}@no-email.local"
        email_verified = False

    library_card = await _generate_unique_library_card(db)
    temp_credential = _generate_temp_credential()

    patron = User(
        email=email_for_record,
        password_hash=await hash_password_async(temp_credential),
        first_name=payload.first_name.strip(),
        last_name=payload.last_name.strip(),
        role=UserRole.PATRON,
        patron_status=PatronStatus.ACTIVE,
        is_active=True,
        library_card=library_card,
        card_type="full",
        email_verified=email_verified,
    )
    if payload.address and payload.address.strip():
        patron.address = payload.address.strip()
    if payload.phone and payload.phone.strip():
        patron.set_phone(payload.phone.strip())

    db.add(patron)
    await db.flush()

    db.add(
        AuditLog(
            admin_id=staff_user.id,
            target_user_id=patron.id,
            action=AuditAction.CREATE_USER,
            details={
                "method": "staff_walkin_registration",
                "library_card": library_card,
                "email_provided": submitted_email is not None,
                "created_by": staff_user.email,
            },
        )
    )

    await db.commit()
    await db.refresh(patron)

    with contextlib.suppress(Exception):  # noqa: BLE001 - best-effort cache invalidation
        await invalidate_patron_reports()

    return StaffCreatePatronResponse(
        id=patron.id,
        first_name=patron.first_name,
        last_name=patron.last_name,
        email=patron.email,
        library_card=library_card,
        temporary_password=temp_credential,
    )


# Keep extracted route groups at the end to preserve FastAPI match order.
router.include_router(export_router)
router.include_router(detail_router)
router.include_router(onboarding_router)
router.include_router(status_router)
router.include_router(profile_router)
