# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Makerspace operating hours and dynamic availability routes."""

from datetime import date, datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from ...core.database import get_db
from ...core.rate_limit import limiter
from ...models.makerspace import (
    MakerspaceReservationStatus,
    MakerspaceWaitlistStatus,
    MakerspaceWaitlist,
)
from ...schemas.makerspace import (
    ResourceOperatingHours,
    DynamicAvailabilityResponse,
    DynamicTimeSlot,
)
from ...services.makerspace_service import (
    MakerspaceResourceService,
)

router = APIRouter()


# =============================================================================
# Operating Hours & Dynamic Availability Endpoints
# =============================================================================


@router.get("/resources/{resource_id}/operating-hours", response_model=ResourceOperatingHours)
@limiter.limit("120/minute")
async def get_resource_operating_hours(
    request: Request,
    resource_id: int,
    db: AsyncSession = Depends(get_db),
):
    """Get the operating hours for a specific resource."""
    resource = await MakerspaceResourceService.get_by_id(db, resource_id)
    if not resource or not resource.is_active:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Resource not found")

    return ResourceOperatingHours(
        resource_id=resource.id,
        resource_name=resource.name,
        available_from=resource.available_from,
        available_until=resource.available_until,
        available_days=resource.available_days,
        buffer_minutes=resource.buffer_minutes,
        min_reservation_hours=resource.min_reservation_hours,
        max_reservation_hours=resource.max_reservation_hours,
    )


@router.get(
    "/resources/{resource_id}/dynamic-availability", response_model=DynamicAvailabilityResponse
)
@limiter.limit("120/minute")
async def get_dynamic_availability(
    request: Request,
    resource_id: int,
    target_date: date = Query(..., description="Date to check availability"),
    slot_duration_minutes: int = Query(60, ge=15, le=480),
    db: AsyncSession = Depends(get_db),
):
    """
    Get dynamically generated time slots based on the resource's operating hours.

    This endpoint returns availability based on the actual operating hours
    configured for the resource, rather than fixed time slots.
    """
    from sqlalchemy import select
    from ...models.makerspace import MakerspaceReservation

    resource = await MakerspaceResourceService.get_by_id(db, resource_id)
    if not resource or not resource.is_active:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Resource not found")

    # Check if the resource is available on this day of week
    day_of_week = target_date.weekday()  # Monday = 0, Sunday = 6
    if day_of_week not in resource.available_days:
        return DynamicAvailabilityResponse(
            resource_id=resource.id,
            resource_name=resource.name,
            date=target_date,
            operating_hours=ResourceOperatingHours(
                resource_id=resource.id,
                resource_name=resource.name,
                available_from=resource.available_from,
                available_until=resource.available_until,
                available_days=resource.available_days,
                buffer_minutes=resource.buffer_minutes,
                min_reservation_hours=resource.min_reservation_hours,
                max_reservation_hours=resource.max_reservation_hours,
            ),
            slots=[],
            waitlist_count=0,
        )

    # Parse operating hours
    from datetime import timedelta

    open_hour, open_minute = map(int, resource.available_from.split(":"))
    close_hour, close_minute = map(int, resource.available_until.split(":"))

    start_dt = datetime.combine(
        target_date,
        datetime.min.time().replace(hour=open_hour, minute=open_minute, tzinfo=timezone.utc),
    )
    end_dt = datetime.combine(
        target_date,
        datetime.min.time().replace(hour=close_hour, minute=close_minute, tzinfo=timezone.utc),
    )

    # Get existing reservations for this date
    result = await db.execute(
        select(MakerspaceReservation)
        .where(MakerspaceReservation.resource_id == resource_id)
        .where(
            MakerspaceReservation.status.in_(
                [
                    MakerspaceReservationStatus.pending,
                    MakerspaceReservationStatus.confirmed,
                    MakerspaceReservationStatus.checked_in,
                ]
            )
        )
        .where(MakerspaceReservation.start_time >= start_dt)
        .where(MakerspaceReservation.end_time <= end_dt)
    )
    reservations = result.scalars().all()

    # Build reservation lookup by time
    reserved_slots = {}
    for res in reservations:
        reserved_slots[(res.start_time, res.end_time)] = res.id

    # Generate time slots
    slots = []
    current_time = start_dt
    slot_duration = timedelta(minutes=slot_duration_minutes)
    buffer = timedelta(minutes=resource.buffer_minutes)
    now = datetime.now(timezone.utc)

    while current_time + slot_duration <= end_dt:
        slot_end = current_time + slot_duration
        is_past = current_time < now

        # Check if this slot overlaps with any reservation
        is_available = True
        reservation_id = None

        for (res_start, res_end), res_id in reserved_slots.items():
            # Check for overlap
            if not (slot_end <= res_start or current_time >= res_end):
                is_available = False
                reservation_id = res_id
                break

        slots.append(
            DynamicTimeSlot(
                start_time=current_time,
                end_time=slot_end,
                is_available=is_available and not is_past,
                is_past=is_past,
                reservation_id=reservation_id,
            )
        )

        current_time = slot_end + buffer if buffer.total_seconds() > 0 else slot_end

    # Get waitlist count
    waitlist_result = await db.execute(
        select(MakerspaceWaitlist)
        .where(MakerspaceWaitlist.resource_id == resource_id)
        .where(MakerspaceWaitlist.preferred_date == target_date)
        .where(MakerspaceWaitlist.status == MakerspaceWaitlistStatus.waiting)
    )
    waitlist_count = len(waitlist_result.scalars().all())

    return DynamicAvailabilityResponse(
        resource_id=resource.id,
        resource_name=resource.name,
        date=target_date,
        operating_hours=ResourceOperatingHours(
            resource_id=resource.id,
            resource_name=resource.name,
            available_from=resource.available_from,
            available_until=resource.available_until,
            available_days=resource.available_days,
            buffer_minutes=resource.buffer_minutes,
            min_reservation_hours=resource.min_reservation_hours,
            max_reservation_hours=resource.max_reservation_hours,
        ),
        slots=slots,
        waitlist_count=waitlist_count,
    )
