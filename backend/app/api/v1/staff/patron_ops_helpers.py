# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Search/filter helpers and the patron detail schema shared by the staff patron route modules."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Optional

from sqlalchemy import and_, func, or_

from ....models.user import (
    User,
    PatronStatus,
    name_search_clause,
    email_match_clause,
)
from ....schemas.circulation import CheckoutResponse, HoldResponse
from ....schemas.fine import FineResponse
from ....schemas.user import UserResponse


from .patrons_schemas import (
    CardStatusFilter,
)


def _escape_ilike(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _normalized_contact_search(column, search_text: str):
    safe_text = _escape_ilike(search_text)
    return func.replace(
        func.replace(
            func.replace(
                func.replace(
                    func.replace(func.lower(func.coalesce(column, "")), "-", ""),
                    "(",
                    "",
                ),
                ")",
                "",
            ),
            " ",
            "",
        ),
        ".",
        "",
    ).ilike(f"%{safe_text}%")


def _card_status_today_bounds(now: Optional[datetime] = None):
    anchor = now or datetime.now(timezone.utc)
    today_date = anchor.date()
    today_start = datetime.combine(today_date, datetime.min.time(), tzinfo=timezone.utc)
    plus_30d_end = datetime.combine(
        today_date + timedelta(days=30), datetime.max.time(), tzinfo=timezone.utc
    )
    plus_90d_end = datetime.combine(
        today_date + timedelta(days=90), datetime.max.time(), tzinfo=timezone.utc
    )
    return today_start, plus_30d_end, plus_90d_end


def _card_status_clause(card_status: CardStatusFilter, now: Optional[datetime] = None):
    if card_status == CardStatusFilter.any:
        return None
    today_start, plus_30d_end, plus_90d_end = _card_status_today_bounds(now)
    if card_status == CardStatusFilter.expired:
        return User.card_expires_at < today_start
    if card_status == CardStatusFilter.expiring_30d:
        return and_(
            User.card_expires_at >= today_start,
            User.card_expires_at <= plus_30d_end,
        )
    if card_status == CardStatusFilter.expiring_90d:
        return and_(
            User.card_expires_at >= today_start,
            User.card_expires_at <= plus_90d_end,
        )
    if card_status == CardStatusFilter.active:
        return or_(
            User.card_expires_at >= today_start,
            User.card_expires_at.is_(None),
        )
    return None


def _build_patron_search_filter(search: str):
    search_normalized = search.strip().lower()
    safe_search = _escape_ilike(search_normalized)
    compact_search = "".join(ch for ch in search_normalized if ch.isalnum())

    # first_name/last_name are encrypted at rest: ilike on ciphertext can't
    # work. Name matching is now exact-first/exact-last/last-name-prefix via
    # blind index (substring-anywhere dropped). The remaining fields are not
    # encrypted and keep substring search.
    fields = [
        User.library_card,
        User.phone_last4,
        User.city,
        User.state,
        User.zip_code,
    ]

    text_filters = [field.ilike(f"%{safe_search}%") for field in fields]

    name_clause = name_search_clause(search_normalized)
    if name_clause is not None:
        text_filters.append(name_clause)

    # Email encrypted: exact-match via hash (substring email search dropped).
    email_clause = email_match_clause(search_normalized)
    if email_clause is not None:
        text_filters.append(email_clause)

    if compact_search:
        text_filters.extend(
            [
                User.phone_last4.contains(compact_search[-4:])
                if len(compact_search) >= 4
                else User.phone_last4.contains(compact_search),
                _normalized_contact_search(User.library_card, compact_search),
            ]
        )

    return or_(*text_filters)


class PatronDetailResponse(UserResponse):
    checkouts: list[CheckoutResponse] = []
    holds: list[HoldResponse] = []
    fines: list[FineResponse] = []
    total_fines_owed: Decimal = Decimal("0.00")
    patron_status: Optional[PatronStatus] = None
    card_expires_at: Optional[datetime] = None
