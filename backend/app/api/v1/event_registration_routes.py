# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Event registration management routes."""

from app.core.logging import get_logger
from datetime import datetime, timedelta, timezone
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from ...core.config import get_settings
from ...core.database import get_db
from ...core.pagination import PaginationParams
from ...core.shortcuts import get_or_404
from ...models.event import Event
from ...models.event_registration import EventRegistration, EventRegistrationStatus
from ...models.event_waitlist import EventWaitlistEntry, WaitlistStatus
from ...models.user import User
from ...schemas.event_registration import (
    RegistrationListResponse,
    RegistrationResponse,
    MyEventRegistrationResponse,
)
from .auth import get_current_user
from .dependencies import require_staff
from app.services.notifications.types import NotificationType as NType
from .event_helpers import send_event_email as _send_event_email

logger = get_logger(__name__)

router = APIRouter()


@router.get("/my-registrations", response_model=list[MyEventRegistrationResponse])
async def get_my_registrations(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Get current user's event registrations with full event details."""
    # Match by user_id first (stable even after email change or NULL email),
    # then fall back to email for legacy rows not yet backfilled and for any
    # edge case where user_id is NULL despite a matching email address.
    result = await db.execute(
        select(
            EventRegistration.id,
            EventRegistration.event_id,
            EventRegistration.status,
            EventRegistration.registered_at,
            EventRegistration.reminder_requested,
            Event.title,
            Event.start_time,
            Event.end_time,
            Event.location,
            Event.category,
        )
        .join(Event, Event.id == EventRegistration.event_id)
        .where(
            or_(
                EventRegistration.user_id == current_user.id,
                (
                    EventRegistration.user_id.is_(None)
                    & (func.lower(EventRegistration.patron_email) == func.lower(current_user.email))
                ),
            )
        )
        .where(EventRegistration.status != EventRegistrationStatus.CANCELLED.value)
        .where(Event.start_time >= datetime.now(timezone.utc))
        .order_by(Event.start_time.asc())
    )
    rows = result.all()
    return [
        MyEventRegistrationResponse(
            id=row.id,
            event_id=row.event_id,
            status=row.status,
            registered_at=row.registered_at,
            reminder_requested=row.reminder_requested or False,
            event_title=row.title or "Unknown Event",
            event_start_time=row.start_time,
            event_end_time=row.end_time,
            event_location=row.location,
            event_category=row.category,
        )
        for row in rows
    ]


@router.post(
    "/{event_id}/registrations/{registration_id}/mark-no-show",
    status_code=status.HTTP_200_OK,
)
async def mark_registration_no_show(
    event_id: int,
    registration_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Mark a registration as a no-show.

    Idempotent: re-calling on an already-no_show registration returns success
    without erroring, which lets the staff Registrant Roster bulk action be
    safely retried.

    Returns 404 if the registration does not exist, 422 if the registration
    exists but belongs to a different event than the one in the URL (which
    indicates a client wiring bug, not a missing resource). Requires staff
    or admin role.

    Placed BEFORE GET /{event_id} so the literal `/mark-no-show` suffix is
    matched before the catch-all event-detail handler (see PR #555 for the
    history of route-shadowing in this file).
    """
    result = await db.execute(
        select(EventRegistration).where(EventRegistration.id == registration_id)
    )
    registration = result.scalar_one_or_none()
    if not registration:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Registration not found")
    if registration.event_id != event_id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Registration does not belong to this event",
        )

    if registration.status != EventRegistrationStatus.NO_SHOW.value:
        registration.status = EventRegistrationStatus.NO_SHOW.value
        await db.commit()
        await db.refresh(registration)
        logger.info(
            f"Registration {registration_id} marked no_show by user_id={current_user.id} "
            f"(event_id={event_id})"
        )

    return {"id": registration.id, "status": registration.status}


@router.post(
    "/{event_id}/registrations/{registration_id}/check-in",
    status_code=status.HTTP_201_CREATED,
)
async def check_in_registered_patron(
    event_id: int,
    registration_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Record day-of attendance for a pre-registered patron.

    Replaces the synthetic walk-in row the staff Roster "Mark attended"
    action used to create. The resulting AttendanceCheckIn has
    check_in_method='pre_registered' and registration_id pointing back at
    the EventRegistration, so rollups and per-row attribution are correct.

    Lazily ensures an AttendanceSession exists for the event (one is
    created with sensible defaults if missing), so the frontend doesn't
    have to.

    Idempotent: re-calling for the same (event, registration) returns the
    existing pre_registered check-in row, no double-count.

    Returns 404 if the registration does not exist, 422 if the registration
    exists but belongs to a different event (client wiring bug). Requires
    staff or admin role.

    Placed BEFORE GET /{event_id} so the literal `/check-in` suffix is
    matched before the catch-all event-detail handler (see PR #555 for the
    history of route-shadowing in this file).
    """
    from ...models.attendance import AttendanceSession, AttendanceSessionStatus
    from ...services.attendance_service import AttendanceService

    result = await db.execute(
        select(EventRegistration).where(EventRegistration.id == registration_id)
    )
    registration = result.scalar_one_or_none()
    if not registration:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Registration not found")
    if registration.event_id != event_id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Registration does not belong to this event",
        )

    event = await get_or_404(db, Event, event_id)
    session_q = await db.execute(
        select(AttendanceSession)
        .where(AttendanceSession.event_id == event_id)
        .where(AttendanceSession.status == AttendanceSessionStatus.OPEN)
        .order_by(AttendanceSession.id.desc())
    )
    session = session_q.scalars().first()
    if not session:
        session = await AttendanceService.create_session(
            db=db,
            session_name=event.title,
            session_date=event.start_time.date(),
            staff_id=current_user.id,
            event_id=event.id,
        )

    try:
        check_in = await AttendanceService.check_in_pre_registered(
            db=db,
            session_id=session.id,
            registration_id=registration_id,
            staff_id=current_user.id,
            guest_name=registration.patron_name,
            guest_email=registration.patron_email,
        )
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)) from e

    await db.commit()
    await db.refresh(check_in)
    logger.info(
        f"Registration {registration_id} pre-registered check-in by "
        f"user_id={current_user.id} (event_id={event_id}, "
        f"session_id={session.id}, check_in_id={check_in.id})"
    )

    method_value = (
        check_in.check_in_method.value
        if hasattr(check_in.check_in_method, "value")
        else check_in.check_in_method
    )
    return {
        "id": check_in.id,
        "session_id": check_in.session_id,
        "registration_id": check_in.registration_id,
        "check_in_method": method_value,
        "checked_in_at": check_in.checked_in_at.isoformat() if check_in.checked_in_at else None,
    }


@router.get("/{event_id}/registrations", response_model=RegistrationListResponse)
async def get_event_registrations(
    event_id: int,
    include_waitlist: bool = Query(False, description="Include waitlisted registrations"),
    pagination: PaginationParams = Depends(),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Get all registrations for an event. Requires staff or admin role."""
    # Check event exists
    event = await get_or_404(db, Event, event_id, "Event not found")

    # Build status filter
    statuses = [EventRegistrationStatus.CONFIRMED.value]
    if include_waitlist:
        statuses.append(EventRegistrationStatus.WAITLISTED.value)

    # Count confirmed registrations (always needed for spots_remaining)
    confirmed_count_result = await db.execute(
        select(func.count(EventRegistration.id))
        .where(EventRegistration.event_id == event_id)
        .where(EventRegistration.status == EventRegistrationStatus.CONFIRMED.value)
    )
    confirmed_count = confirmed_count_result.scalar() or 0

    # Count waitlisted registrations
    waitlist_count = 0
    if include_waitlist:
        waitlist_count_result = await db.execute(
            select(func.count(EventRegistration.id))
            .where(EventRegistration.event_id == event_id)
            .where(EventRegistration.status == EventRegistrationStatus.WAITLISTED.value)
        )
        waitlist_count = waitlist_count_result.scalar() or 0

    # Paginated data query
    reg_result = await db.execute(
        select(EventRegistration)
        .where(EventRegistration.event_id == event_id)
        .where(EventRegistration.status.in_(statuses))
        .order_by(EventRegistration.registered_at)
        .offset(pagination.offset)
        .limit(pagination.limit)
    )
    registrations = reg_result.scalars().all()

    spots_remaining = None
    if event.max_attendees:
        spots_remaining = max(0, event.max_attendees - confirmed_count)

    return {
        "registrations": [RegistrationResponse.model_validate(r) for r in registrations],
        "total": confirmed_count,
        "waitlist_count": waitlist_count,
        "spots_remaining": spots_remaining,
    }


@router.delete("/{event_id}/register/{registration_id}", status_code=status.HTTP_204_NO_CONTENT)
async def cancel_registration(
    event_id: int,
    registration_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    # Lock the event row to prevent race conditions during waitlist promotion
    event_result = await db.execute(select(Event).where(Event.id == event_id).with_for_update())
    event = event_result.scalar_one_or_none()
    if not event:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Event not found")

    result = await db.execute(
        select(EventRegistration)
        .where(EventRegistration.id == registration_id)
        .where(EventRegistration.event_id == event_id)
    )
    registration = result.scalar_one_or_none()
    if not registration:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Registration not found")

    # Authorization: only the patron who registered, OR staff/admin, may cancel.
    # The previous version compared a `patron_email` query string param to the
    # registration's email, allowing any authenticated user to cancel anyone's
    # registration by guessing the email. We now use the authenticated user's
    # own email, with a staff bypass mirroring the same role checks used by
    # require_staff (STAFF / ADMIN / SUPER_ADMIN / DIRECTOR).
    from ...models.user import UserRole

    staff_roles = {UserRole.STAFF, UserRole.ADMIN, UserRole.SUPER_ADMIN, UserRole.DIRECTOR}
    is_staff = current_user.role in staff_roles
    if not is_staff and (
        not current_user.email
        or current_user.email.lower() != (registration.patron_email or "").lower()
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You may only cancel your own registration",
        )

    # Check if already cancelled
    if registration.status == EventRegistrationStatus.CANCELLED.value:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Registration already cancelled"
        )

    was_confirmed = registration.status == EventRegistrationStatus.CONFIRMED.value
    registration.status = EventRegistrationStatus.CANCELLED.value

    # Promote first waitlisted person if a confirmed spot was freed
    promoted_registration = None
    if was_confirmed and event.max_attendees:
        waitlist_result = await db.execute(
            select(EventRegistration)
            .where(EventRegistration.event_id == event_id)
            .where(EventRegistration.status == EventRegistrationStatus.WAITLISTED.value)
            .order_by(EventRegistration.registered_at)
            .limit(1)
        )
        next_in_line = waitlist_result.scalar_one_or_none()
        if next_in_line:
            next_in_line.status = EventRegistrationStatus.CONFIRMED.value
            promoted_registration = next_in_line

    # Send waitlist promotion email before commit, mirroring the
    # confirmation-email send in register_for_event (events.py); the
    # failure-swallowing try/except lives in event_helpers.send_event_email.
    if promoted_registration:
        await _send_event_email(
            NType.EVENT_WAITLIST_PROMOTED,
            promoted_registration.patron_email,
            {
                "patron_name": promoted_registration.patron_name,
                "event_title": event.title,
                "event_date": event.start_time.strftime("%B %d, %Y"),
                "event_time": event.start_time.strftime("%I:%M %p"),
                "event_location": event.location or "See event details",
            },
            db,
        )

    # Notify the new waitlist only after legacy waitlisted registrations drain.
    # The patron claims the available seat with a 15-minute magic link.
    new_waitlist_notified = None
    if was_confirmed and event.max_attendees and not promoted_registration:
        new_waitlist_result = await db.execute(
            select(EventWaitlistEntry)
            .where(EventWaitlistEntry.event_id == event_id)
            .where(EventWaitlistEntry.status == WaitlistStatus.WAITING.value)
            .order_by(EventWaitlistEntry.created_at)
            .limit(1)
            .with_for_update()
        )
        next_waitlister = new_waitlist_result.scalar_one_or_none()
        if next_waitlister:
            import secrets as _secrets

            next_waitlister.status = WaitlistStatus.NOTIFIED.value
            next_waitlister.notified_at = datetime.now(timezone.utc)
            next_waitlister.claim_token = _secrets.token_urlsafe(32)
            next_waitlister.claim_token_expires_at = datetime.now(timezone.utc) + timedelta(
                minutes=15
            )
            new_waitlist_notified = next_waitlister

    if new_waitlist_notified:
        settings = get_settings()
        site_url = settings.frontend_url.rstrip("/")
        claim_url = (
            f"{site_url}/events/detail/{event_id}?claim_token={new_waitlist_notified.claim_token}"
        )
        await _send_event_email(
            NType.EVENT_WAITLIST_SPOT_AVAILABLE,
            new_waitlist_notified.email,
            {
                "patron_name": new_waitlist_notified.name or "",
                "event_title": event.title,
                "event_date": event.start_time.strftime("%B %d, %Y"),
                "event_time": event.start_time.strftime("%I:%M %p"),
                "event_location": event.location or "See event details",
                "claim_url": claim_url,
                "claim_minutes": 15,
            },
            db,
        )

    cancelled_email = registration.patron_email
    cancelled_name = registration.patron_name
    promoted_email = promoted_registration.patron_email if promoted_registration else None
    promoted_name = promoted_registration.patron_name if promoted_registration else None

    await db.commit()

    # Transactional emails (CAN-SPAM safe — no marketing CTAs).
    await _send_event_cancellation_email(event, cancelled_email, cancelled_name, db)
    if promoted_registration and promoted_email:
        await _send_event_waitlist_promoted_email(event, promoted_email, promoted_name, db)

    response = {"message": "Registration cancelled successfully"}
    if promoted_registration:
        response["promoted_email"] = promoted_registration.patron_email

    return response


async def _send_event_cancellation_email(event, recipient_email, patron_name, db):
    await _send_event_email(
        NType.EVENT_REGISTRATION_CANCELLED,
        recipient_email,
        {
            "patron_name": patron_name or "",
            "event_title": event.title,
            "event_date": event.start_time.strftime("%B %d, %Y"),
            "event_time": event.start_time.strftime("%I:%M %p"),
            "event_location": event.location or "See event details",
        },
        db,
    )


async def _send_event_waitlist_promoted_email(event, recipient_email, patron_name, db):
    await _send_event_email(
        NType.EVENT_WAITLIST_PROMOTED,
        recipient_email,
        {
            "patron_name": patron_name or "",
            "event_title": event.title,
            "event_date": event.start_time.strftime("%B %d, %Y"),
            "event_time": event.start_time.strftime("%I:%M %p"),
            "event_location": event.location or "See event details",
        },
        db,
    )


@router.delete(
    "/{event_id}/registrations/{registration_id}/admin", status_code=status.HTTP_204_NO_CONTENT
)
async def staff_cancel_registration(
    event_id: int,
    registration_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Cancel a registration on behalf of a patron. Requires staff or admin role."""
    # Lock the event row to prevent race conditions during waitlist promotion
    event_result = await db.execute(select(Event).where(Event.id == event_id).with_for_update())
    event = event_result.scalar_one_or_none()
    if not event:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Event not found")

    result = await db.execute(
        select(EventRegistration)
        .where(EventRegistration.id == registration_id)
        .where(EventRegistration.event_id == event_id)
    )
    registration = result.scalar_one_or_none()
    if not registration:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Registration not found")

    # Check if already cancelled
    if registration.status == EventRegistrationStatus.CANCELLED.value:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Registration already cancelled"
        )

    was_confirmed = registration.status == EventRegistrationStatus.CONFIRMED.value
    registration.status = EventRegistrationStatus.CANCELLED.value

    # Promote first waitlisted person if a confirmed spot was freed
    promoted_registration = None
    if was_confirmed and event.max_attendees:
        waitlist_result = await db.execute(
            select(EventRegistration)
            .where(EventRegistration.event_id == event_id)
            .where(EventRegistration.status == EventRegistrationStatus.WAITLISTED.value)
            .order_by(EventRegistration.registered_at)
            .limit(1)
        )
        next_in_line = waitlist_result.scalar_one_or_none()
        if next_in_line:
            next_in_line.status = EventRegistrationStatus.CONFIRMED.value
            promoted_registration = next_in_line

    # Send waitlist promotion email before commit, mirroring the
    # confirmation-email send in register_for_event (events.py); the
    # failure-swallowing try/except lives in event_helpers.send_event_email.
    if promoted_registration:
        await _send_event_email(
            NType.EVENT_WAITLIST_PROMOTED,
            promoted_registration.patron_email,
            {
                "patron_name": promoted_registration.patron_name,
                "event_title": event.title,
                "event_date": event.start_time.strftime("%B %d, %Y"),
                "event_time": event.start_time.strftime("%I:%M %p"),
                "event_location": event.location or "See event details",
            },
            db,
        )

    cancelled_email = registration.patron_email
    cancelled_name = registration.patron_name
    promoted_email = promoted_registration.patron_email if promoted_registration else None
    promoted_name = promoted_registration.patron_name if promoted_registration else None

    await db.commit()

    # Transactional emails (CAN-SPAM safe — no marketing CTAs).
    await _send_event_cancellation_email(event, cancelled_email, cancelled_name, db)
    if promoted_registration and promoted_email:
        await _send_event_waitlist_promoted_email(event, promoted_email, promoted_name, db)

    response = {
        "message": "Registration cancelled successfully",
        "cancelled_email": cancelled_email,
    }
    if promoted_registration:
        response["promoted_email"] = promoted_registration.patron_email

    return response


@router.post(
    "/{event_id}/registrations/{registration_id}/acknowledge-accommodation",
    status_code=status.HTTP_200_OK,
)
async def acknowledge_accommodation(
    event_id: int,
    registration_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Mark an accommodation request as acknowledged by staff.

    Records who acknowledged it and when, so patrons can be reassured the
    request has been read & arranged. Requires staff or admin role.
    """
    result = await db.execute(
        select(EventRegistration)
        .where(EventRegistration.id == registration_id)
        .where(EventRegistration.event_id == event_id)
    )
    registration = result.scalar_one_or_none()
    if not registration:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Registration not found")

    registration.accommodation_acknowledged_at = datetime.now(timezone.utc)
    registration.accommodation_acknowledged_by = current_user.id
    await db.commit()

    return {"ok": True}
