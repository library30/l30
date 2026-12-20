# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Read side of the bookmobile schedule: what the public sees, closures applied."""

from collections.abc import Sequence
from datetime import UTC, date, datetime, time, timedelta
from typing import Any, cast

from sqlalchemy import delete, func, or_, select
from sqlalchemy import ColumnElement
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ConflictError, ResourceNotFoundError, ValidationError
from app.core.timezone_utils import utc_to_local
from app.models.bookmobile import BookmobileStop, BookmobileVisit, BookmobileVisitStatus
from app.models.emergency_operations import BuildingClosure
from app.models.multi_branch import Branch, BranchClosure, BranchStatus, BranchType, LibrarySystem
from app.schemas.bookmobile import (
    PublicBookmobile,
    PublicNextVisit,
    PublicStop,
    PublicStopWithNext,
    PublicVisit,
    StaffStop,
    StaffVisit,
    StopCreate,
    StopUpdate,
    VisitCreate,
    VisitRepeatCreate,
    VisitRepeatResult,
    VisitUpdate,
)
from app.services.geocoding_service import GeocodingService

BUILDING_CLOSURE_FALLBACK = "The library is closed"
DEFAULT_TIMEZONE = "UTC"

# Largest UTC offset is 14 hours, so one day of slack on each side keeps every
# closure that could touch the range; closure_reason then decides exactly.
_UTC_SLACK = timedelta(days=1)


def _active_bookmobile_branches():
    return (
        select(Branch, LibrarySystem.timezone)
        .join(LibrarySystem, LibrarySystem.id == Branch.library_system_id, isouter=True)
        .where(
            Branch.branch_type == BranchType.BOOKMOBILE.value,
            Branch.status == BranchStatus.ACTIVE.value,
        )
    )


async def library_now(db: AsyncSession, now_utc: datetime | None = None) -> datetime:
    row = (await db.execute(_active_bookmobile_branches().order_by(Branch.id).limit(1))).first()
    tz = (row[1] if row else None) or DEFAULT_TIMEZONE
    return utc_to_local(now_utc or datetime.now(UTC), tz)


async def library_today(db: AsyncSession, now_utc: datetime | None = None) -> date:
    return (await library_now(db, now_utc)).date()


def closure_reason(
    visit_date: date,
    branch_id: int,
    branch_closures: Sequence[BranchClosure],
    building_closures: Sequence[BuildingClosure],
    tz: str,
    visit_start: time | None = None,
    visit_end: time | None = None,
) -> str | None:
    """Public reason a closure cancels a visit on this date, or None.

    A branch closure with both start_time and end_time is partial-day: it only
    counts when the visit's [visit_start, visit_end) overlaps that window. With
    no visit times given, it is treated as a whole-day closure.
    """
    for closure in branch_closures:
        if closure.start_date <= visit_date <= closure.end_date and (
            closure.branch_id == branch_id or closure.is_system_wide
        ):
            partial = closure.start_time and closure.end_time
            if (
                partial
                and visit_start is not None
                and visit_end is not None
                and not (visit_start < closure.end_time and closure.start_time < visit_end)
            ):
                continue
            return cast(str, closure.reason)

    for building in building_closures:
        if not building.is_active:
            continue
        if building.branches_affected is not None and branch_id not in building.branches_affected:
            continue
        if utc_to_local(cast(datetime, building.closure_start), tz).date() > visit_date:
            continue
        reopening = cast(datetime | None, building.actual_reopening or building.estimated_reopening)
        if reopening is not None and utc_to_local(reopening, tz).date() < visit_date:
            continue
        return cast(str | None, building.public_message) or BUILDING_CLOSURE_FALLBACK
    return None


async def _load_closures(
    db: AsyncSession, start: date, end: date
) -> tuple[list[BranchClosure], list[BuildingClosure]]:
    """Every closure that overlaps [start, end], including ones that began earlier."""
    branch_closures = (
        await db.scalars(
            select(BranchClosure).where(
                cast(ColumnElement[bool], BranchClosure.start_date <= end),
                cast(ColumnElement[bool], BranchClosure.end_date >= start),
            )
        )
    ).all()

    range_start = datetime.combine(start, datetime.min.time(), tzinfo=UTC) - _UTC_SLACK
    range_end = (
        datetime.combine(end, datetime.min.time(), tzinfo=UTC) + timedelta(days=1) + _UTC_SLACK
    )
    reopening: ColumnElement[datetime | None] = func.coalesce(
        BuildingClosure.actual_reopening, BuildingClosure.estimated_reopening
    )
    building_closures = (
        await db.scalars(
            select(BuildingClosure).where(
                BuildingClosure.is_active.is_(True),
                cast(ColumnElement[bool], BuildingClosure.closure_start <= range_end),
                or_(reopening.is_(None), reopening >= range_start),
            )
        )
    ).all()
    return list(branch_closures), list(building_closures)


def _public_stop(stop: BookmobileStop) -> PublicStop:
    return PublicStop(
        id=stop.id,
        name=stop.name,
        address_line1=stop.address_line1,
        city=stop.city,
        state=stop.state,
        zip_code=stop.zip_code,
        latitude=stop.latitude,
        longitude=stop.longitude,
        location_notes=stop.location_notes,
    )


def _visit_query(*conditions, include_hidden_stops: bool = False):
    stop_visible = () if include_hidden_stops else (BookmobileStop.is_active.is_(True),)
    return (
        select(BookmobileVisit, BookmobileStop, Branch, LibrarySystem.timezone)
        .join(BookmobileStop, BookmobileStop.id == BookmobileVisit.stop_id)
        .join(Branch, Branch.id == BookmobileStop.branch_id)
        .join(LibrarySystem, LibrarySystem.id == Branch.library_system_id, isouter=True)
        .where(
            *stop_visible,
            Branch.branch_type == BranchType.BOOKMOBILE.value,
            Branch.status == BranchStatus.ACTIVE.value,
            *conditions,
        )
        .order_by(
            BookmobileVisit.visit_date,
            BookmobileVisit.start_time,
            BookmobileStop.display_order,
            BookmobileStop.id,
        )
    )


def _effective_reason(visit, branch_id, tz, branch_closures, building_closures) -> str | None:
    """Why this visit shows as canceled, or None if it is running."""
    if visit.status == BookmobileVisitStatus.CANCELLED.value:
        return visit.cancellation_reason
    return closure_reason(
        visit.visit_date,
        branch_id,
        branch_closures,
        building_closures,
        tz,
        visit.start_time,
        visit.end_time,
    )


async def get_schedule(db: AsyncSession, start: date, end: date) -> list[PublicVisit]:
    rows = (
        await db.execute(
            _visit_query(BookmobileVisit.visit_date >= start, BookmobileVisit.visit_date <= end)
        )
    ).all()
    branch_closures, building_closures = await _load_closures(db, start, end)

    visits = []
    for visit, stop, branch, tz in rows:
        own_cancelled = visit.status == BookmobileVisitStatus.CANCELLED.value
        reason = _effective_reason(
            visit, branch.id, tz or DEFAULT_TIMEZONE, branch_closures, building_closures
        )
        canceled = own_cancelled or reason is not None
        visits.append(
            PublicVisit(
                id=visit.id,
                visit_date=visit.visit_date,
                start_time=visit.start_time,
                end_time=visit.end_time,
                status="cancelled" if canceled else "scheduled",
                cancellation_reason=reason if canceled else None,
                stop=_public_stop(stop),
                bookmobile_id=branch.id,
                bookmobile_name=branch.name,
            )
        )
    return visits


async def _next_visits(
    db: AsyncSession,
    today: date,
    now: datetime | None = None,
    *,
    include_hidden_stops: bool = False,
) -> dict[int, PublicNextVisit]:
    """Each stop's first scheduled visit from `today` that no closure cancels.

    With `now` (library-local), a visit today that has already ended is skipped.
    """
    rows = (
        await db.execute(
            _visit_query(
                BookmobileVisit.visit_date >= today,
                BookmobileVisit.status == BookmobileVisitStatus.SCHEDULED.value,
                include_hidden_stops=include_hidden_stops,
            )
        )
    ).all()
    next_by_stop: dict[int, PublicNextVisit] = {}
    if rows:
        branch_closures, building_closures = await _load_closures(
            db, today, max(visit.visit_date for visit, *_ in rows)
        )
        for visit, stop, branch, tz in rows:
            if stop.id in next_by_stop:
                continue
            if now is not None and visit.visit_date == today and visit.end_time <= now.time():
                continue
            if (
                _effective_reason(
                    visit, branch.id, tz or DEFAULT_TIMEZONE, branch_closures, building_closures
                )
                is None
            ):
                next_by_stop[stop.id] = PublicNextVisit(
                    visit_date=visit.visit_date,
                    start_time=visit.start_time,
                    end_time=visit.end_time,
                )
    return next_by_stop


async def list_bookmobiles(
    db: AsyncSession, today: date, now: datetime | None = None
) -> list[PublicBookmobile]:
    branches = (await db.execute(_active_bookmobile_branches().order_by(Branch.id))).all()
    stops = (
        await db.scalars(
            select(BookmobileStop)
            .where(BookmobileStop.is_active.is_(True))
            .order_by(BookmobileStop.display_order, BookmobileStop.id)
        )
    ).all()
    next_by_stop = await _next_visits(db, today, now)

    return [
        PublicBookmobile(
            id=branch.id,
            name=branch.name,
            phone=branch.phone,
            stops=[
                PublicStopWithNext(
                    **_public_stop(stop).model_dump(), next_visit=next_by_stop.get(stop.id)
                )
                for stop in stops
                if stop.branch_id == branch.id
            ],
        )
        for branch, _tz in branches
    ]


# ---- Staff writes ----

_ADDRESS_FIELDS = ("address_line1", "city", "state", "zip_code")


def _staff_stop(stop: BookmobileStop, next_visit: PublicNextVisit | None = None) -> StaffStop:
    return StaffStop(
        **_public_stop(stop).model_dump(),
        next_visit=next_visit,
        branch_id=stop.branch_id,
        is_active=stop.is_active,
        display_order=stop.display_order or 0,
        needs_map_point=stop.latitude is None or stop.longitude is None,
    )


async def _get_stop(db: AsyncSession, stop_id: int) -> BookmobileStop:
    stop = await db.get(BookmobileStop, stop_id)
    if stop is None:
        raise ResourceNotFoundError(message="Stop not found")
    return stop


async def _get_visit(db: AsyncSession, visit_id: int) -> BookmobileVisit:
    visit = await db.get(BookmobileVisit, visit_id)
    if visit is None:
        raise ResourceNotFoundError(message="Visit not found")
    return visit


async def _geocode(stop: BookmobileStop) -> tuple[float | None, float | None]:
    parts = [getattr(stop, field) for field in _ADDRESS_FIELDS]
    address = ", ".join(part for part in parts if part)
    point = await GeocodingService.geocode_address(address) if address else None
    return point if point else (None, None)


async def list_stops_staff(
    db: AsyncSession, today: date, now: datetime | None = None
) -> list[StaffStop]:
    stops = (
        await db.scalars(
            select(BookmobileStop).order_by(BookmobileStop.display_order, BookmobileStop.id)
        )
    ).all()
    next_by_stop = await _next_visits(db, today, now, include_hidden_stops=True)
    return [_staff_stop(stop, next_by_stop.get(stop.id)) for stop in stops]


async def create_stop(db: AsyncSession, data: StopCreate) -> StaffStop:
    branch = await db.get(Branch, data.branch_id)
    if branch is None or branch.branch_type != BranchType.BOOKMOBILE.value:
        raise ValidationError(message="Stops can only be added to a bookmobile branch")
    stop = BookmobileStop(**data.model_dump())
    if stop.latitude is None:
        stop.latitude, stop.longitude = await _geocode(stop)
    db.add(stop)
    await db.commit()
    await db.refresh(stop)
    return _staff_stop(stop)


async def update_stop(db: AsyncSession, stop_id: int, data: StopUpdate) -> StaffStop:
    stop = await _get_stop(db, stop_id)
    changes = data.model_dump(exclude_unset=True)
    address_changed = any(
        field in changes and changes[field] != getattr(stop, field) for field in _ADDRESS_FIELDS
    )
    for field, value in changes.items():
        setattr(stop, field, value)
    if address_changed and data.latitude is None:
        stop.latitude, stop.longitude = await _geocode(stop)
    await db.commit()
    await db.refresh(stop)
    return _staff_stop(stop)


async def delete_stop(db: AsyncSession, stop_id: int) -> None:
    stop = await _get_stop(db, stop_id)
    await db.execute(delete(BookmobileVisit).where(BookmobileVisit.stop_id == stop.id))
    await db.delete(stop)
    await db.commit()


async def _staff_visits(db: AsyncSession, visits: Sequence[BookmobileVisit]) -> list[StaffVisit]:
    """Staff view of visits. closure_reason is independent of the visit's own status."""
    if not visits:
        return []
    stop_ids = {visit.stop_id for visit in visits}
    rows: Sequence[tuple[int, int, str | None]] = (
        (
            await db.execute(
                select(BookmobileStop.id, Branch.id, LibrarySystem.timezone)
                .join(Branch, Branch.id == BookmobileStop.branch_id)
                .join(LibrarySystem, LibrarySystem.id == Branch.library_system_id, isouter=True)
                .where(BookmobileStop.id.in_(stop_ids))
            )
        )
        .tuples()
        .all()
    )
    context = {stop_id: (branch_id, tz or DEFAULT_TIMEZONE) for stop_id, branch_id, tz in rows}
    branch_closures, building_closures = await _load_closures(
        db, min(v.visit_date for v in visits), max(v.visit_date for v in visits)
    )
    result = []
    for visit in visits:
        branch_id, tz = context[visit.stop_id]
        result.append(
            StaffVisit(
                id=visit.id,
                stop_id=visit.stop_id,
                visit_date=visit.visit_date,
                start_time=visit.start_time,
                end_time=visit.end_time,
                status=visit.status,
                cancellation_reason=visit.cancellation_reason,
                closure_reason=closure_reason(
                    visit.visit_date,
                    branch_id,
                    branch_closures,
                    building_closures,
                    tz,
                    visit.start_time,
                    visit.end_time,
                ),
            )
        )
    return result


async def _staff_visit(db: AsyncSession, visit: BookmobileVisit) -> StaffVisit:
    return (await _staff_visits(db, [visit]))[0]


async def _slot_taken(
    db: AsyncSession,
    stop_id: int,
    visit_date: date,
    start_time: time,
    exclude_id: int | None = None,
) -> bool:
    query = select(BookmobileVisit.id).where(
        BookmobileVisit.stop_id == stop_id,
        BookmobileVisit.visit_date == visit_date,
        BookmobileVisit.start_time == start_time,
    )
    if exclude_id is not None:
        query = query.where(BookmobileVisit.id != exclude_id)
    return (await db.scalar(query.limit(1))) is not None


async def list_stop_visits(db: AsyncSession, stop_id: int, from_date: date) -> list[StaffVisit]:
    await _get_stop(db, stop_id)
    visits = (
        await db.scalars(
            select(BookmobileVisit)
            .where(BookmobileVisit.stop_id == stop_id, BookmobileVisit.visit_date >= from_date)
            .order_by(BookmobileVisit.visit_date, BookmobileVisit.start_time)
        )
    ).all()
    return await _staff_visits(db, visits)


async def add_visit(
    db: AsyncSession, stop_id: int, data: VisitCreate, user_id: int | None
) -> StaffVisit:
    await _get_stop(db, stop_id)
    if await _slot_taken(db, stop_id, data.visit_date, data.start_time):
        raise ConflictError(message="A visit already exists at that date and time")
    visit = BookmobileVisit(
        stop_id=stop_id,
        visit_date=data.visit_date,
        start_time=data.start_time,
        end_time=data.end_time,
        created_by_id=user_id,
    )
    db.add(visit)
    await db.commit()
    await db.refresh(visit)
    return await _staff_visit(db, visit)


def repeat_dates(first: date, last: date, every_n_weeks: int) -> list[date]:
    dates = []
    current = first
    while current <= last:
        dates.append(current)
        current += timedelta(weeks=every_n_weeks)
    return dates


async def repeat_visits(
    db: AsyncSession, stop_id: int, data: VisitRepeatCreate, user_id: int | None
) -> VisitRepeatResult:
    await _get_stop(db, stop_id)
    dates = repeat_dates(data.first_date, data.last_date, data.every_n_weeks)
    taken = set(
        await db.scalars(
            select(BookmobileVisit.visit_date).where(
                BookmobileVisit.stop_id == stop_id,
                BookmobileVisit.start_time == data.start_time,
                BookmobileVisit.visit_date.in_(dates),
            )
        )
    )
    new_dates = [d for d in dates if d not in taken]
    db.add_all(
        BookmobileVisit(
            stop_id=stop_id,
            visit_date=d,
            start_time=data.start_time,
            end_time=data.end_time,
            created_by_id=user_id,
        )
        for d in new_dates
    )
    await db.commit()
    return VisitRepeatResult(created=len(new_dates), skipped=len(dates) - len(new_dates))


async def move_visit(db: AsyncSession, visit_id: int, data: VisitUpdate) -> StaffVisit:
    visit = await _get_visit(db, visit_id)
    visit_date = data.visit_date or visit.visit_date
    start_time = data.start_time or visit.start_time
    end_time = data.end_time or visit.end_time
    if end_time <= start_time:
        raise ValidationError(message="end_time must be after start_time")
    if await _slot_taken(db, visit.stop_id, visit_date, start_time, exclude_id=visit.id):
        raise ConflictError(message="A visit already exists at that date and time")
    visit.visit_date, visit.start_time, visit.end_time = visit_date, start_time, end_time
    await db.commit()
    await db.refresh(visit)
    return await _staff_visit(db, visit)


async def delete_visit(db: AsyncSession, visit_id: int) -> None:
    await db.delete(await _get_visit(db, visit_id))
    await db.commit()


async def clear_future_visits(db: AsyncSession, stop_id: int, from_date: date) -> int:
    await _get_stop(db, stop_id)
    result = cast(
        CursorResult[Any],
        await db.execute(
            delete(BookmobileVisit).where(
                BookmobileVisit.stop_id == stop_id, BookmobileVisit.visit_date >= from_date
            )
        ),
    )
    await db.commit()
    return result.rowcount


async def cancel_visit(db: AsyncSession, visit_id: int, reason: str, user_id: int) -> StaffVisit:
    visit = await _get_visit(db, visit_id)
    if visit.status == BookmobileVisitStatus.CANCELLED.value:
        raise ConflictError(message="Visit is already canceled")
    visit.status = BookmobileVisitStatus.CANCELLED.value
    visit.cancellation_reason = reason
    visit.cancelled_by_id = user_id
    visit.cancelled_at = datetime.now(UTC)
    await db.commit()
    await db.refresh(visit)
    return await _staff_visit(db, visit)


async def restore_visit(db: AsyncSession, visit_id: int) -> StaffVisit:
    visit = await _get_visit(db, visit_id)
    if visit.status != BookmobileVisitStatus.CANCELLED.value:
        raise ConflictError(message="Only a canceled visit can be restored")
    visit.status = BookmobileVisitStatus.SCHEDULED.value
    visit.cancellation_reason = None
    visit.cancelled_by_id = None
    visit.cancelled_at = None
    await db.commit()
    await db.refresh(visit)
    return await _staff_visit(db, visit)
