# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Staff patron account routes: library card printing and account settings."""

from app.core.logging import get_logger
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ....core.config import get_settings
from ....core.database import get_db
from ....core.frontend_routes import routes
from ....core.shortcuts import get_or_404
from ....core.rate_limit import limiter
from ....models.notification import NotificationPreferences
from ....models.user import (
    User,
)
from ..dependencies import require_staff
from .patrons_account_schemas import (
    AccountSettingsResponse,
    AccountSettingsUpdate,
    CardPrintHistory,
    CardPrintedRequest,
    CardPrintedResponse,
    LibraryCardData,
)

settings = get_settings()
logger = get_logger(__name__)

router = APIRouter()


# =============================================================================
# Library Card Printing Endpoints
# =============================================================================


@router.get("/{patron_id}/card", response_model=LibraryCardData)
async def get_library_card_data(
    patron_id: int,
    card_type: str = Query("standard", description="Card type: standard, youth, senior"),
    renew_if_expired: bool = Query(
        False, description="Set new expiration if card is expired or not set"
    ),
    staff_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """
    Get patron data formatted for library card printing.

    If renew_if_expired is True and the patron's card is expired (or has no expiration set),
    the card expiration will be updated to a new date based on the library system's
    card_expiry_years setting.
    """
    from ....core.authorization import calculate_card_expiration_date, get_card_expiry_years

    patron = await get_or_404(db, User, patron_id, "Patron not found")

    # Generate library card number if not exists
    library_card = patron.library_card
    if not library_card:
        # Generate a new library card number
        library_card = f"LSC{patron_id:08d}"
        patron.library_card = library_card

    # Handle card expiration date
    expiration_date = patron.card_expires_at

    # If no expiration set or renew_if_expired flag is set and card is expired
    needs_new_expiration = expiration_date is None or (
        renew_if_expired and patron.is_card_expired()
    )
    if needs_new_expiration:
        # Get card expiry years from library system settings
        expiry_years = await get_card_expiry_years(patron, db)
        expiration_date = calculate_card_expiration_date(expiry_years=expiry_years)
        patron.card_expires_at = expiration_date
        logger.info(
            f"Card expiration set for patron {patron_id} to {expiration_date.isoformat()} "
            f"by staff {staff_user.id}"
        )

    await db.commit()
    await db.refresh(patron)

    return LibraryCardData(
        patron_id=patron.id,
        patron_name=f"{patron.first_name} {patron.last_name}",
        library_card_number=library_card,
        barcode_value=library_card,
        library_name=settings.app_name,
        library_logo_url=routes.url(settings.frontend_url, routes.logo),
        expiration_date=expiration_date,
        card_type=card_type,
        issue_date=datetime.now(timezone.utc),
        patron_photo_url=patron.photo_url,
    )


@router.post(
    "/{patron_id}/card-printed",
    response_model=CardPrintedResponse,
    status_code=status.HTTP_201_CREATED,
)
@limiter.limit("30/minute")
async def log_card_printed(
    request: Request,
    patron_id: int,
    print_request: CardPrintedRequest,
    staff_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """
    Log that a library card was printed for this patron.
    Tracks print history for replacement card management.
    """
    await get_or_404(db, User, patron_id, "Patron not found")

    # For now, we'll return a simple response
    # In a full implementation, you would create a CardPrintLog model
    logger.info(
        f"Library card printed for patron {patron_id} by staff {staff_user.id}",
        extra={
            "patron_id": patron_id,
            "staff_id": staff_user.id,
            "card_type": print_request.card_type,
            "is_replacement": print_request.is_replacement,
            "reason": print_request.reason,
        },
    )

    return CardPrintedResponse(
        message="Card print logged successfully",
        print_count=1,  # Would query actual count from database
        print_history=[
            CardPrintHistory(
                id=1,
                printed_at=datetime.now(timezone.utc),
                card_type=print_request.card_type,
                is_replacement=print_request.is_replacement,
                reason=print_request.reason,
                printed_by_id=staff_user.id,
                printed_by_name=f"{staff_user.first_name} {staff_user.last_name}",
            )
        ],
    )


# =============================================================================
# Account Settings Endpoints
# =============================================================================


@router.get("/{patron_id}/settings", response_model=AccountSettingsResponse)
async def get_patron_account_settings(
    patron_id: int,
    staff_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """Get account settings for a patron."""
    await get_or_404(db, User, patron_id, "Patron not found")

    # Get notification preferences
    prefs_result = await db.execute(
        select(NotificationPreferences).where(NotificationPreferences.user_id == patron_id)
    )
    prefs = prefs_result.scalar_one_or_none()

    # Count saved searches and reading lists
    # These would come from their respective models
    saved_searches_count = 0
    reading_lists_count = 0

    return AccountSettingsResponse(
        patron_id=patron_id,
        notification_email=prefs.email_enabled if prefs else True,
        notification_sms=prefs.sms_enabled if prefs else False,
        notification_hold_ready=prefs.hold_ready_enabled if prefs else True,
        notification_due_reminder=prefs.due_reminder_enabled if prefs else True,
        notification_overdue=prefs.overdue_enabled if prefs else True,
        checkout_limit=25,  # Would come from patron settings or default
        hold_limit=10,
        saved_searches_count=saved_searches_count,
        reading_lists_count=reading_lists_count,
    )


@router.put("/{patron_id}/settings", response_model=AccountSettingsResponse)
@limiter.limit("30/minute")
async def update_patron_account_settings(
    request: Request,
    patron_id: int,
    settings_update: AccountSettingsUpdate,
    staff_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """Update account settings for a patron on their behalf."""
    await get_or_404(db, User, patron_id, "Patron not found")

    # Get or create notification preferences
    prefs_result = await db.execute(
        select(NotificationPreferences).where(NotificationPreferences.user_id == patron_id)
    )
    prefs = prefs_result.scalar_one_or_none()

    if not prefs:
        prefs = NotificationPreferences(user_id=patron_id)
        db.add(prefs)

    # Update notification preferences
    if settings_update.notification_email is not None:
        prefs.email_enabled = settings_update.notification_email
    if settings_update.notification_sms is not None:
        prefs.sms_enabled = settings_update.notification_sms
    if settings_update.notification_hold_ready is not None:
        prefs.hold_ready_enabled = settings_update.notification_hold_ready
    if settings_update.notification_due_reminder is not None:
        prefs.due_reminder_enabled = settings_update.notification_due_reminder
    if settings_update.notification_overdue is not None:
        prefs.overdue_enabled = settings_update.notification_overdue

    await db.commit()

    logger.info(
        f"Account settings updated for patron {patron_id} by staff {staff_user.id}",
        extra={"patron_id": patron_id, "staff_id": staff_user.id},
    )

    return await get_patron_account_settings(patron_id, staff_user, db)
