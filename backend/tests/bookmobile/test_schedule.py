# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
from datetime import UTC, date, datetime, time

import pytest

from app.models.bookmobile import BookmobileStop, BookmobileVisit, BookmobileVisitStatus
from app.models.emergency_operations import BuildingClosure
from app.models.multi_branch import BranchClosure, BranchStatus
from app.schemas.bookmobile import (
    BookmobileListResponse,
    PublicBookmobile,
    PublicNextVisit,
    PublicStop,
    PublicStopWithNext,
    PublicVisit,
    ScheduleResponse,
)
from app.services.bookmobile_service import (
    BUILDING_CLOSURE_FALLBACK,
    closure_reason,
    get_schedule,
    library_now,
    library_today,
    list_bookmobiles,
)

TORONTO = "America/Toronto"
D = date(2026, 12, 15)


def _branch_closure(branch_id=1, start=D, end=D, reason="Staff day", system_wide=False):
    return BranchClosure(
        branch_id=branch_id,
        start_date=start,
        end_date=end,
        reason=reason,
        is_system_wide=system_wide,
    )


def _building_closure(
    start=datetime(2026, 12, 1, 12, tzinfo=UTC),
    estimated=None,
    actual=None,
    branches=None,
    active=True,
    public_message=None,
    reason_details="details",
    staff_message=None,
):
    return BuildingClosure(
        closure_reason="other",
        reason_details=reason_details,
        closure_start=start,
        estimated_reopening=estimated,
        actual_reopening=actual,
        branches_affected=branches,
        is_active=active,
        public_message=public_message,
        staff_message=staff_message,
    )


# ---- closure_reason (pure) ----


def test_branch_closure_applies():
    assert closure_reason(D, 1, [_branch_closure(1)], [], TORONTO) == "Staff day"
    assert closure_reason(D, 2, [_branch_closure(1)], [], TORONTO) is None


def _partial_closure():
    closure = _branch_closure(reason="Water main")
    closure.start_time = time(9, 0)
    closure.end_time = time(12, 0)
    return closure


def test_partial_day_branch_closure_overlapping_visit():
    reason = closure_reason(D, 1, [_partial_closure()], [], TORONTO, time(10, 0), time(11, 30))
    assert reason == "Water main"


def test_partial_day_branch_closure_not_overlapping_visit():
    assert (
        closure_reason(D, 1, [_partial_closure()], [], TORONTO, time(13, 0), time(14, 30)) is None
    )
    # Touching at the boundary is not an overlap.
    assert closure_reason(D, 1, [_partial_closure()], [], TORONTO, time(12, 0), time(13, 0)) is None


def test_partial_day_closure_without_visit_times_is_whole_day():
    assert closure_reason(D, 1, [_partial_closure()], [], TORONTO) == "Water main"


def test_system_wide_branch_closure_applies():
    closure = _branch_closure(branch_id=99, system_wide=True, reason="Holiday")
    assert closure_reason(D, 1, [closure], [], TORONTO) == "Holiday"


def test_building_closure_naming_bookmobile():
    closure = _building_closure(
        estimated=datetime(2026, 12, 20, tzinfo=UTC), branches=[1, 5], public_message="Flooding"
    )
    assert closure_reason(D, 1, [], [closure], TORONTO) == "Flooding"


def test_building_closure_all_branches():
    closure = _building_closure(estimated=datetime(2026, 12, 20, tzinfo=UTC), branches=None)
    assert closure_reason(D, 7, [], [closure], TORONTO) == BUILDING_CLOSURE_FALLBACK


def test_building_closure_other_branch_ignored():
    closure = _building_closure(estimated=datetime(2026, 12, 20, tzinfo=UTC), branches=[5])
    assert closure_reason(D, 1, [], [closure], TORONTO) is None


def test_inactive_building_closure_ignored():
    closure = _building_closure(estimated=datetime(2026, 12, 20, tzinfo=UTC), active=False)
    assert closure_reason(D, 1, [], [closure], TORONTO) is None


def test_building_closure_open_ended():
    closure = _building_closure()
    assert (
        closure_reason(date(2027, 12, 15), 1, [], [closure], TORONTO) == BUILDING_CLOSURE_FALLBACK
    )


def test_building_closure_actual_reopening_wins_over_estimate():
    closure = _building_closure(
        estimated=datetime(2026, 12, 30, tzinfo=UTC), actual=datetime(2026, 12, 10, tzinfo=UTC)
    )
    assert closure_reason(date(2026, 12, 11), 1, [], [closure], TORONTO) is None


def test_building_closure_public_text_only():
    closure = _building_closure(reason_details="gas leak", staff_message="call Dana")
    assert closure_reason(D, 1, [], [closure], TORONTO) == "The library is closed"


def test_building_closure_uses_library_local_dates():
    closure = _building_closure(
        start=datetime(2026, 12, 16, 5, 30, tzinfo=UTC),
        estimated=datetime(2026, 12, 16, 20, 0, tzinfo=UTC),
    )
    # 05:30 UTC is 00:30 on Dec 16 in Toronto.
    assert closure_reason(date(2026, 12, 16), 1, [], [closure], TORONTO) is not None
    assert closure_reason(date(2026, 12, 15), 1, [], [closure], TORONTO) is None
    # 05:30 UTC is 22:30 on Dec 15 in Denver.
    assert closure_reason(date(2026, 12, 15), 1, [], [closure], "America/Denver") is not None


# ---- library_today ----


async def test_library_today_uses_library_timezone(test_db, bookmobile_branch):
    now = datetime(2026, 12, 16, 3, 0, tzinfo=UTC)
    assert await library_today(test_db, now) == date(2026, 12, 15)


async def test_library_today_without_bookmobile_is_utc(test_db):
    now = datetime(2026, 12, 16, 3, 0, tzinfo=UTC)
    assert await library_today(test_db, now) == date(2026, 12, 16)


# ---- database level ----


def _visit(stop, day, start=time(10, 0), end=time(11, 0), **kwargs):
    return BookmobileVisit(
        stop_id=stop.id, visit_date=day, start_time=start, end_time=end, **kwargs
    )


async def _add(test_db, *rows):
    test_db.add_all(rows)
    await test_db.commit()


async def test_schedule_orders_and_marks_own_cancellations(test_db, bookmobile_branch, stop):
    later_stop = BookmobileStop(branch_id=bookmobile_branch.id, name="Library Lot", display_order=1)
    await _add(test_db, later_stop)
    await _add(
        test_db,
        _visit(later_stop, date(2027, 1, 5), time(9, 0), time(10, 0)),
        _visit(stop, date(2027, 1, 5), time(9, 0), time(10, 0)),
        _visit(stop, date(2027, 1, 5), time(8, 0), time(8, 30)),
        _visit(stop, date(2027, 1, 4)),
        _visit(
            stop,
            date(2027, 1, 12),
            status=BookmobileVisitStatus.CANCELLED.value,
            cancellation_reason="Bus repair",
        ),
    )
    visits = await get_schedule(test_db, date(2027, 1, 1), date(2027, 1, 31))
    assert [(v.visit_date.day, v.start_time.hour, v.stop.name) for v in visits] == [
        (4, 10, "Riverside Senior Center"),
        (5, 8, "Riverside Senior Center"),
        (5, 9, "Riverside Senior Center"),
        (5, 9, "Library Lot"),
        (12, 10, "Riverside Senior Center"),
    ]
    assert visits[-1].status == "cancelled"
    assert visits[-1].cancellation_reason == "Bus repair"
    assert visits[0].status == "scheduled"
    assert visits[0].cancellation_reason is None


async def test_db_branch_closure_marks_visit(test_db, bookmobile_branch, stop):
    await _add(
        test_db,
        _visit(stop, date(2027, 1, 6)),
        _visit(stop, date(2027, 1, 13)),
        BranchClosure(
            branch_id=bookmobile_branch.id,
            start_date=date(2027, 1, 6),
            end_date=date(2027, 1, 6),
            reason="Snow day",
        ),
    )
    visits = await get_schedule(test_db, date(2027, 1, 1), date(2027, 1, 31))
    assert [(v.status, v.cancellation_reason) for v in visits] == [
        ("cancelled", "Snow day"),
        ("scheduled", None),
    ]


async def test_db_partial_day_closure_only_cancels_overlapping_visit(
    test_db, bookmobile_branch, stop
):
    await _add(
        test_db,
        _visit(stop, date(2027, 1, 6), time(10, 0), time(11, 30)),
        _visit(stop, date(2027, 1, 6), time(13, 0), time(14, 30)),
        BranchClosure(
            branch_id=bookmobile_branch.id,
            start_date=date(2027, 1, 6),
            end_date=date(2027, 1, 6),
            start_time=time(9, 0),
            end_time=time(12, 0),
            reason="Water main",
        ),
    )
    visits = await get_schedule(test_db, date(2027, 1, 1), date(2027, 1, 31))
    assert [(v.start_time.hour, v.status) for v in visits] == [(10, "cancelled"), (13, "scheduled")]


async def test_db_branch_closure_starting_before_range_applies(test_db, bookmobile_branch, stop):
    await _add(
        test_db,
        _visit(stop, date(2027, 1, 6)),
        BranchClosure(
            branch_id=bookmobile_branch.id,
            start_date=date(2026, 12, 20),
            end_date=date(2027, 1, 10),
            reason="Renovation",
        ),
    )
    (visit,) = await get_schedule(test_db, date(2027, 1, 1), date(2027, 1, 31))
    assert visit.status == "cancelled"


async def test_db_open_ended_building_closure_before_range(test_db, bookmobile_branch, stop):
    await _add(
        test_db,
        _visit(stop, date(2027, 1, 5)),
        _visit(stop, date(2027, 1, 12)),
        _visit(stop, date(2027, 1, 19)),
        _building_closure(start=datetime(2026, 4, 26, 12, tzinfo=UTC)),
    )
    visits = await get_schedule(test_db, date(2027, 1, 1), date(2027, 1, 28))
    assert len(visits) == 3
    assert {(v.status, v.cancellation_reason) for v in visits} == {
        ("cancelled", "The library is closed")
    }


async def test_db_building_closure_ended_before_range_ignored(test_db, bookmobile_branch, stop):
    await _add(
        test_db,
        _visit(stop, date(2027, 1, 5)),
        _building_closure(
            start=datetime(2026, 4, 26, tzinfo=UTC), actual=datetime(2026, 5, 2, tzinfo=UTC)
        ),
    )
    (visit,) = await get_schedule(test_db, date(2027, 1, 1), date(2027, 1, 28))
    assert visit.status == "scheduled"


async def test_db_next_visit_skips_closure(test_db, bookmobile_branch, stop):
    today = date(2027, 1, 4)
    await _add(
        test_db,
        _visit(stop, date(2027, 1, 5)),
        _visit(stop, date(2027, 1, 12)),
        _branch_closure(bookmobile_branch.id, date(2027, 1, 5), date(2027, 1, 5), "Snow day"),
    )
    (bookmobile,) = await list_bookmobiles(test_db, today)
    assert bookmobile.stops[0].next_visit.visit_date == date(2027, 1, 12)


async def test_next_visit_skips_own_cancellation(test_db, bookmobile_branch, stop):
    today = date(2027, 1, 4)
    await _add(
        test_db,
        _visit(stop, date(2027, 1, 3)),
        _visit(stop, date(2027, 1, 5), status=BookmobileVisitStatus.CANCELLED.value),
        _visit(stop, date(2027, 1, 12)),
    )
    (bookmobile,) = await list_bookmobiles(test_db, today)
    assert bookmobile.stops[0].next_visit.visit_date == date(2027, 1, 12)


async def test_next_visit_none_when_nothing_ahead(test_db, bookmobile_branch, stop):
    (bookmobile,) = await list_bookmobiles(test_db, date(2027, 1, 4))
    assert bookmobile.stops[0].next_visit is None


async def test_bookmobile_phone_comes_from_branch(test_db, bookmobile_branch, stop):
    bookmobile_branch.phone = "555-0100"
    await test_db.commit()
    (bookmobile,) = await list_bookmobiles(test_db, date(2027, 1, 4))
    assert (bookmobile.name, bookmobile.phone) == ("Bookmobile", "555-0100")


async def test_hidden_stop_excluded(test_db, bookmobile_branch, stop):
    stop.is_active = False
    await _add(test_db, _visit(stop, date(2027, 1, 5)))
    assert await get_schedule(test_db, date(2027, 1, 1), date(2027, 1, 31)) == []
    (bookmobile,) = await list_bookmobiles(test_db, date(2027, 1, 4))
    assert bookmobile.stops == []


async def test_inactive_bookmobile_excluded(test_db, bookmobile_branch, stop):
    bookmobile_branch.status = BranchStatus.TEMPORARILY_CLOSED.value
    await _add(test_db, _visit(stop, date(2027, 1, 5)))
    assert await get_schedule(test_db, date(2027, 1, 1), date(2027, 1, 31)) == []
    assert await list_bookmobiles(test_db, date(2027, 1, 4)) == []


async def test_schedule_names_each_bookmobile(test_db, bookmobile_branch, second_bookmobile, stop):
    other = BookmobileStop(branch_id=second_bookmobile.id, name="Elm Park")
    await _add(test_db, other)
    await _add(test_db, _visit(stop, date(2027, 1, 5)), _visit(other, date(2027, 1, 6)))
    visits = await get_schedule(test_db, date(2027, 1, 1), date(2027, 1, 31))
    assert {v.bookmobile_name for v in visits} == {"Bookmobile", "Bookmobile 2"}


# ---- public contract ----

STOP_KEYS = {
    "id",
    "name",
    "address_line1",
    "city",
    "state",
    "zip_code",
    "latitude",
    "longitude",
    "location_notes",
}


@pytest.mark.parametrize(
    ("model", "keys"),
    [
        (PublicStop, STOP_KEYS),
        (PublicNextVisit, {"visit_date", "start_time", "end_time"}),
        (PublicStopWithNext, STOP_KEYS | {"next_visit"}),
        (PublicBookmobile, {"id", "name", "phone", "stops"}),
        (BookmobileListResponse, {"bookmobiles"}),
        (
            PublicVisit,
            {
                "id",
                "visit_date",
                "start_time",
                "end_time",
                "status",
                "cancellation_reason",
                "stop",
                "bookmobile_id",
                "bookmobile_name",
            },
        ),
        (ScheduleResponse, {"start", "end", "visits"}),
    ],
)
def test_public_key_sets_exact(model, keys):
    assert set(model.model_fields) == keys


async def test_next_visit_skips_visit_that_already_ended_today(test_db, bookmobile_branch, stop):
    today = date(2027, 1, 5)
    now = datetime(2027, 1, 5, 12, 0)
    await _add(
        test_db,
        _visit(stop, today, start=time(9), end=time(11)),
        _visit(stop, date(2027, 1, 12)),
    )
    (bookmobile,) = await list_bookmobiles(test_db, today, now)
    assert bookmobile.stops[0].next_visit.visit_date == date(2027, 1, 12)


async def test_next_visit_keeps_visit_still_running_today(test_db, bookmobile_branch, stop):
    today = date(2027, 1, 5)
    now = datetime(2027, 1, 5, 10, 0)
    await _add(
        test_db,
        _visit(stop, today, start=time(9), end=time(11)),
        _visit(stop, date(2027, 1, 12)),
    )
    (bookmobile,) = await list_bookmobiles(test_db, today, now)
    assert bookmobile.stops[0].next_visit.visit_date == today


async def test_library_now_uses_library_timezone(test_db, bookmobile_branch):
    now = datetime(2026, 12, 16, 3, 0, tzinfo=UTC)
    local = await library_now(test_db, now)
    assert (local.date(), local.hour) == (date(2026, 12, 15), 22)
