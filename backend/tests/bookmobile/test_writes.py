# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
from datetime import date, time
from unittest.mock import AsyncMock, patch

import pytest
from pydantic import ValidationError as PydanticValidationError
from sqlalchemy import select

from app.core.exceptions import ConflictError, ResourceNotFoundError, ValidationError
from app.models.bookmobile import BookmobileStop, BookmobileVisit, BookmobileVisitStatus
from app.models.multi_branch import BranchClosure
from app.schemas.bookmobile import (
    StopCreate,
    StopUpdate,
    VisitCancel,
    VisitCreate,
    VisitRepeatCreate,
    VisitUpdate,
)
from app.services import bookmobile_service as svc
from app.services.geocoding_service import GeocodingService

T10 = time(10, 0)
T1130 = time(11, 30)


def _repeat(first, last, n=1, start=T10, end=T1130):
    return VisitRepeatCreate(
        first_date=first, last_date=last, every_n_weeks=n, start_time=start, end_time=end
    )


async def _visit(test_db, stop, visit_date, start=T10, end=T1130):
    row = BookmobileVisit(stop_id=stop.id, visit_date=visit_date, start_time=start, end_time=end)
    test_db.add(row)
    await test_db.commit()
    await test_db.refresh(row)
    return row


# ---- repeat_dates (pure) ----


def test_repeat_dates_weekly():
    assert len(svc.repeat_dates(date(2027, 1, 5), date(2027, 1, 26), 1)) == 4


def test_repeat_dates_every_2_weeks():
    assert svc.repeat_dates(date(2027, 1, 5), date(2027, 3, 2), 2) == [
        date(2027, 1, 5),
        date(2027, 1, 19),
        date(2027, 2, 2),
        date(2027, 2, 16),
        date(2027, 3, 2),
    ]


def test_repeat_dates_every_4_weeks_across_year():
    dates = svc.repeat_dates(date(2027, 1, 28), date(2027, 12, 31), 4)
    assert len(dates) == 13
    assert dates[-1] == date(2027, 12, 30)


# ---- schema validation ----


def test_repeat_rejects_long_range():
    first = date(2027, 1, 1)
    _repeat(first, date(2028, 1, 2))  # 366 days: allowed
    with pytest.raises(PydanticValidationError):
        _repeat(first, date(2028, 1, 3))  # 367 days


def test_repeat_rejects_every_5_weeks():
    with pytest.raises(PydanticValidationError):
        _repeat(date(2027, 1, 5), date(2027, 3, 2), n=5)


def test_repeat_rejects_last_before_first():
    with pytest.raises(PydanticValidationError):
        _repeat(date(2027, 3, 2), date(2027, 1, 5))


def test_visit_rejects_end_before_start():
    with pytest.raises(PydanticValidationError):
        VisitCreate(visit_date=date(2027, 1, 5), start_time=T1130, end_time=T10)
    with pytest.raises(PydanticValidationError):
        VisitCreate(visit_date=date(2027, 1, 5), start_time=T10, end_time=T10)


def test_stop_rejects_one_coordinate():
    with pytest.raises(PydanticValidationError):
        StopCreate(branch_id=1, name="X", latitude=40.0)


def test_stop_rejects_out_of_range_coordinates():
    with pytest.raises(PydanticValidationError):
        StopCreate(branch_id=1, name="X", latitude=91.0, longitude=0.0)
    with pytest.raises(PydanticValidationError):
        StopCreate(branch_id=1, name="X", latitude=0.0, longitude=181.0)


def test_stop_update_rejects_null_name():
    with pytest.raises(PydanticValidationError):
        StopUpdate(name=None)


# ---- visits ----


async def test_repeat_skips_existing(test_db, stop):
    await _visit(test_db, stop, date(2027, 1, 19))
    result = await svc.repeat_visits(
        test_db, stop.id, _repeat(date(2027, 1, 5), date(2027, 3, 2), 2), None
    )
    assert (result.created, result.skipped) == (4, 1)
    rows = (
        await test_db.scalars(select(BookmobileVisit).where(BookmobileVisit.stop_id == stop.id))
    ).all()
    assert len(rows) == 5


async def test_repeat_unknown_stop_404(test_db):
    with pytest.raises(ResourceNotFoundError):
        await svc.repeat_visits(test_db, 999999, _repeat(date(2027, 1, 5), date(2027, 1, 12)), None)


async def test_add_visit_duplicate_slot_conflicts(test_db, stop):
    data = VisitCreate(visit_date=date(2027, 1, 5), start_time=T10, end_time=T1130)
    await svc.add_visit(test_db, stop.id, data, None)
    with pytest.raises(ConflictError):
        await svc.add_visit(test_db, stop.id, data, None)


async def test_cancel_one_of_two_same_day(test_db, stop, test_staff):
    morning = await _visit(test_db, stop, date(2027, 1, 5), time(9, 0), time(10, 0))
    afternoon = await _visit(test_db, stop, date(2027, 1, 5), time(14, 0), time(15, 0))
    result = await svc.cancel_visit(test_db, morning.id, "Flat tire", test_staff.id)
    assert result.status == "cancelled"
    assert result.cancellation_reason == "Flat tire"
    await test_db.refresh(morning)
    await test_db.refresh(afternoon)
    assert morning.cancelled_by_id == test_staff.id
    assert morning.cancelled_at is not None
    assert afternoon.status == BookmobileVisitStatus.SCHEDULED.value


async def test_cancel_twice_conflicts(test_db, stop, test_staff):
    visit = await _visit(test_db, stop, date(2027, 1, 5))
    await svc.cancel_visit(test_db, visit.id, "Flat tire", test_staff.id)
    with pytest.raises(ConflictError):
        await svc.cancel_visit(test_db, visit.id, "Again", test_staff.id)


async def test_restore_clears_cancel_fields(test_db, stop, test_staff):
    visit = await _visit(test_db, stop, date(2027, 1, 5))
    await svc.cancel_visit(test_db, visit.id, "Flat tire", test_staff.id)
    result = await svc.restore_visit(test_db, visit.id)
    assert result.status == "scheduled"
    assert result.cancellation_reason is None
    await test_db.refresh(visit)
    assert visit.cancelled_by_id is None
    assert visit.cancelled_at is None
    assert visit.cancellation_reason is None


async def test_restore_refused_for_scheduled_visit(test_db, stop):
    visit = await _visit(test_db, stop, date(2027, 1, 5))
    with pytest.raises(ConflictError):
        await svc.restore_visit(test_db, visit.id)


async def test_cancel_unknown_visit_404(test_db, test_staff):
    with pytest.raises(ResourceNotFoundError):
        await svc.cancel_visit(test_db, 999999, "x", test_staff.id)


async def test_move_visit_success(test_db, stop):
    visit = await _visit(test_db, stop, date(2027, 1, 5))
    result = await svc.move_visit(
        test_db,
        visit.id,
        VisitUpdate(visit_date=date(2027, 1, 6), start_time=time(13, 0), end_time=time(14, 0)),
    )
    assert (result.visit_date, result.start_time, result.end_time) == (
        date(2027, 1, 6),
        time(13, 0),
        time(14, 0),
    )


async def test_move_visit_end_before_merged_start_rejected(test_db, stop):
    visit = await _visit(test_db, stop, date(2027, 1, 5))  # ends 11:30
    with pytest.raises(ValidationError):
        await svc.move_visit(test_db, visit.id, VisitUpdate(start_time=time(12, 0)))


async def test_move_visit_into_taken_slot_conflicts(test_db, stop):
    await _visit(test_db, stop, date(2027, 1, 5))
    other = await _visit(test_db, stop, date(2027, 1, 6))
    with pytest.raises(ConflictError):
        await svc.move_visit(test_db, other.id, VisitUpdate(visit_date=date(2027, 1, 5)))


async def test_delete_visit(test_db, stop):
    visit = await _visit(test_db, stop, date(2027, 1, 5))
    await svc.delete_visit(test_db, visit.id)
    assert await test_db.get(BookmobileVisit, visit.id) is None
    with pytest.raises(ResourceNotFoundError):
        await svc.delete_visit(test_db, visit.id)


async def test_clear_future_visits(test_db, stop):
    for d in (date(2027, 1, 5), date(2027, 1, 19), date(2027, 2, 2)):
        await _visit(test_db, stop, d)
    assert await svc.clear_future_visits(test_db, stop.id, date(2027, 1, 19)) == 2
    left = (await test_db.scalars(select(BookmobileVisit.visit_date))).all()
    assert left == [date(2027, 1, 5)]


async def test_staff_visit_shows_closure_reason(test_db, stop, bookmobile_branch):
    visit = await _visit(test_db, stop, date(2027, 1, 5))
    test_db.add(
        BranchClosure(
            branch_id=bookmobile_branch.id,
            start_date=date(2027, 1, 5),
            end_date=date(2027, 1, 5),
            reason="Staff day",
        )
    )
    await test_db.commit()
    rows = await svc.list_stop_visits(test_db, stop.id, date(2027, 1, 1))
    assert [r.id for r in rows] == [visit.id]
    assert rows[0].closure_reason == "Staff day"
    assert rows[0].status == "scheduled"


async def test_staff_visit_partial_closure_without_overlap(test_db, stop, bookmobile_branch):
    await _visit(test_db, stop, date(2027, 1, 5))  # 10:00-11:30
    test_db.add(
        BranchClosure(
            branch_id=bookmobile_branch.id,
            start_date=date(2027, 1, 5),
            end_date=date(2027, 1, 5),
            reason="Afternoon only",
            start_time=time(13, 0),
            end_time=time(15, 0),
        )
    )
    await test_db.commit()
    rows = await svc.list_stop_visits(test_db, stop.id, date(2027, 1, 1))
    assert rows[0].closure_reason is None


# ---- stops ----


def _geocode(result):
    return patch.object(GeocodingService, "geocode_address", AsyncMock(return_value=result))


async def test_create_stop_rejects_non_bookmobile_branch(test_db, regular_branch):
    with pytest.raises(ValidationError):
        await svc.create_stop(test_db, StopCreate(branch_id=regular_branch.id, name="X"))


async def test_create_stop_unknown_branch_rejected(test_db):
    with pytest.raises(ValidationError):
        await svc.create_stop(test_db, StopCreate(branch_id=999999, name="X"))


async def test_create_stop_geocodes(test_db, bookmobile_branch):
    data = StopCreate(
        branch_id=bookmobile_branch.id,
        name="Park",
        address_line1="1 Main St",
        city="Provo",
        state="UT",
        zip_code="84601",
    )
    with _geocode((40.1, -111.2)) as mock:
        stop = await svc.create_stop(test_db, data)
    mock.assert_awaited_once_with("1 Main St, Provo, UT, 84601")
    assert (stop.latitude, stop.longitude) == (40.1, -111.2)
    assert stop.needs_map_point is False
    assert stop.is_active is True
    assert stop.next_visit is None


async def test_create_stop_geocode_miss_saves_without_point(test_db, bookmobile_branch):
    data = StopCreate(branch_id=bookmobile_branch.id, name="Park", address_line1="Nowhere")
    with _geocode(None):
        stop = await svc.create_stop(test_db, data)
    assert stop.latitude is None
    assert stop.needs_map_point is True


async def test_create_stop_without_address_does_not_geocode(test_db, bookmobile_branch):
    with _geocode((1.0, 2.0)) as mock:
        stop = await svc.create_stop(test_db, StopCreate(branch_id=bookmobile_branch.id, name="P"))
    mock.assert_not_awaited()
    assert stop.needs_map_point is True


async def test_create_stop_with_coords_skips_geocode(test_db, bookmobile_branch):
    data = StopCreate(
        branch_id=bookmobile_branch.id,
        name="Park",
        address_line1="1 Main St",
        latitude=41.0,
        longitude=-112.0,
    )
    with _geocode((40.1, -111.2)) as mock:
        stop = await svc.create_stop(test_db, data)
    mock.assert_not_awaited()
    assert (stop.latitude, stop.longitude) == (41.0, -112.0)


async def test_update_address_regeocodes(test_db, stop):
    with _geocode((42.0, -113.0)) as mock:
        result = await svc.update_stop(test_db, stop.id, StopUpdate(city="Ogden"))
    mock.assert_awaited_once_with("Ogden")
    assert (result.latitude, result.longitude) == (42.0, -113.0)
    assert result.city == "Ogden"


async def test_update_unchanged_address_does_not_regeocode(test_db, stop):
    stop.city = "Ogden"
    await test_db.commit()
    with _geocode((42.0, -113.0)) as mock:
        await svc.update_stop(test_db, stop.id, StopUpdate(city="Ogden"))
    mock.assert_not_awaited()


async def test_update_notes_does_not_regeocode(test_db, stop):
    with _geocode((42.0, -113.0)) as mock:
        result = await svc.update_stop(
            test_db, stop.id, StopUpdate(location_notes="Back lot", display_order=3)
        )
    mock.assert_not_awaited()
    assert (result.latitude, result.longitude) == (40.0, -111.0)
    assert result.location_notes == "Back lot"
    assert result.display_order == 3


async def test_update_unknown_stop_404(test_db):
    with pytest.raises(ResourceNotFoundError):
        await svc.update_stop(test_db, 999999, StopUpdate(name="X"))


async def test_delete_stop_removes_visits(test_db, stop):
    visit = await _visit(test_db, stop, date(2027, 1, 5))
    visit_id, stop_id = visit.id, stop.id
    await svc.delete_stop(test_db, stop_id)
    test_db.expire_all()
    assert await test_db.get(BookmobileStop, stop_id) is None
    assert await test_db.get(BookmobileVisit, visit_id) is None


async def test_list_stops_staff_includes_hidden_and_next_visit(test_db, stop, bookmobile_branch):
    hidden = BookmobileStop(
        branch_id=bookmobile_branch.id, name="Hidden", is_active=False, display_order=5
    )
    test_db.add(hidden)
    await test_db.commit()
    await _visit(test_db, stop, date(2027, 1, 5))
    rows = await svc.list_stops_staff(test_db, date(2027, 1, 1))
    by_id = {r.id: r for r in rows}
    assert set(by_id) == {stop.id, hidden.id}
    assert by_id[hidden.id].is_active is False
    assert by_id[stop.id].next_visit.visit_date == date(2027, 1, 5)
    assert by_id[stop.id].branch_id == bookmobile_branch.id
    assert by_id[stop.id].needs_map_point is False


async def test_visit_cancel_schema_requires_reason():
    with pytest.raises(PydanticValidationError):
        VisitCancel(reason="")
