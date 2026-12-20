# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
from datetime import UTC, datetime, time, timedelta
from unittest.mock import patch

import pytest
from sqlalchemy import func, select

from app.models.bookmobile import BookmobileStop, BookmobileVisit
from app.models.emergency_operations import BuildingClosure
from app.models.multi_branch import BranchHours, DayOfWeek
from app.models.user import User, UserRole
from app.seeds.bootstrap_library_system import LibrarySystemBootstrap
from app.services.bookmobile_service import get_schedule, library_today
import scripts.seed_bookmobile_demo as seed_module
from scripts.seed_bookmobile_demo import (
    delete_bookmobile_hours,
    reopen_closure,
    seed_demo_stops,
)

HOURS = {"monday": (time(9, 0), time(17, 0)), "sunday": None}


async def _count(db, model, *where):
    return await db.scalar(select(func.count(model.id)).where(*where))


async def test_create_branch_hours_skips_bookmobile(test_db, bookmobile_branch, regular_branch):
    bootstrap = LibrarySystemBootstrap(test_db)
    await bootstrap._create_branch_hours(bookmobile_branch, HOURS)
    await bootstrap._create_branch_hours(regular_branch, HOURS)
    await test_db.commit()

    assert await _count(test_db, BranchHours, BranchHours.branch_id == bookmobile_branch.id) == 0
    assert await _count(test_db, BranchHours, BranchHours.branch_id == regular_branch.id) == 2


async def test_seed_runs_once(test_db, bookmobile_branch):
    first = await seed_demo_stops(test_db)
    second = await seed_demo_stops(test_db)

    assert first["stops"] == 5
    assert first["branches_seeded"] == 1
    assert second == {"branches_seeded": 0, "branches_skipped": 1, "stops": 0, "visits": 0}
    assert await _count(test_db, BookmobileStop) == 5
    assert await _count(test_db, BookmobileVisit) == first["visits"]


async def test_seed_skips_branch_with_stops(test_db, stop, second_bookmobile):
    counts = await seed_demo_stops(test_db)

    assert counts["branches_skipped"] == 1
    assert counts["branches_seeded"] == 1
    assert await _count(test_db, BookmobileStop, BookmobileStop.branch_id == stop.branch_id) == 1
    assert (
        await _count(test_db, BookmobileStop, BookmobileStop.branch_id == second_bookmobile.id) == 5
    )


async def test_seed_never_calls_geocoder(test_db, bookmobile_branch):
    with patch("app.services.bookmobile_service.GeocodingService") as geocoder:
        await seed_demo_stops(test_db)
    geocoder.assert_not_called()
    stops = (await test_db.scalars(select(BookmobileStop))).all()
    # Branch has no coordinates and there is no main branch: stops stay unpinned.
    assert all(s.latitude is None and s.longitude is None for s in stops)


async def test_seed_offsets_from_branch_point(test_db, bookmobile_branch):
    bookmobile_branch.latitude, bookmobile_branch.longitude = 43.0, -79.0
    await test_db.commit()
    await seed_demo_stops(test_db)
    stops = (await test_db.scalars(select(BookmobileStop))).all()
    assert all(abs(s.latitude - 43.0) < 0.05 and abs(s.longitude + 79.0) < 0.05 for s in stops)
    assert len({(s.latitude, s.longitude) for s in stops}) == 5


async def test_seed_visits_within_a_year(test_db, bookmobile_branch):
    counts = await seed_demo_stops(test_db)
    today = await library_today(test_db)
    visits = (await test_db.scalars(select(BookmobileVisit))).all()

    assert len(visits) == counts["visits"] > 0
    assert min(v.visit_date for v in visits) >= today
    assert max(v.visit_date for v in visits) <= today + timedelta(days=365)
    assert all(v.start_time < v.end_time for v in visits)
    # one bookmobile cannot be at two stops on the same day
    assert len({v.visit_date for v in visits}) == len(visits)
    stop_ids = {v.stop_id for v in visits}
    assert len(stop_ids) == 5


async def test_delete_hours_only_bookmobile(test_db, bookmobile_branch, regular_branch):
    for branch in (bookmobile_branch, regular_branch):
        test_db.add(
            BranchHours(
                branch_id=branch.id,
                day_of_week=DayOfWeek.MONDAY,
                is_closed=False,
                open_time=time(9, 0),
                close_time=time(17, 0),
            )
        )
    await test_db.commit()

    assert await delete_bookmobile_hours(test_db) == 1
    assert await _count(test_db, BranchHours, BranchHours.branch_id == bookmobile_branch.id) == 0
    assert await _count(test_db, BranchHours, BranchHours.branch_id == regular_branch.id) == 1


async def _super_admin(test_db, email="root@example.com", active=True):
    user = User(
        email=email,
        password_hash="x",
        first_name="Super",
        last_name="Admin",
        role=UserRole.SUPER_ADMIN,
        is_active=active,
        email_verified=True,
    )
    test_db.add(user)
    await test_db.commit()
    await test_db.refresh(user)
    return user


def _closure():
    return BuildingClosure(
        closure_reason="other",
        reason_details="demo",
        closure_start=datetime.now(UTC) - timedelta(days=30),
        is_active=True,
    )


async def test_reopen_closure_ends_it(test_db, bookmobile_branch):
    await seed_demo_stops(test_db)
    today = await library_today(test_db)
    closure, other = _closure(), _closure()
    test_db.add_all([closure, other])
    await test_db.commit()
    admin = await _super_admin(test_db)

    window_end = today + timedelta(days=30)
    before = await get_schedule(test_db, today, window_end)
    assert before and all(v.status == "cancelled" for v in before)

    await reopen_closure(test_db, closure.id)
    other_id = other.id
    await test_db.refresh(closure)
    await test_db.refresh(other)

    assert closure.is_active is False
    assert closure.actual_reopening is not None
    assert closure.updated_by_id == admin.id
    assert other.id == other_id and other.is_active is True  # only the given id ended

    # `other` is still open, so reopen it too to see visits come back
    await reopen_closure(test_db, other.id)
    after = await get_schedule(test_db, today, window_end)
    assert after and all(v.status == "scheduled" for v in after)


async def test_reopen_closure_uses_lowest_active_super_admin(test_db):
    await _super_admin(test_db, "inactive@example.com", active=False)
    active = await _super_admin(test_db, "active@example.com")
    await _super_admin(test_db, "later@example.com")
    closure = _closure()
    test_db.add(closure)
    await test_db.commit()

    await reopen_closure(test_db, closure.id)
    await test_db.refresh(closure)
    assert closure.updated_by_id == active.id


async def test_reopen_closure_without_super_admin_errors(test_db):
    closure = _closure()
    test_db.add(closure)
    await test_db.commit()
    with pytest.raises(LookupError, match="super_admin"):
        await reopen_closure(test_db, closure.id)


async def test_reopen_closure_unknown_id_errors(test_db):
    await _super_admin(test_db)
    with pytest.raises(ValueError, match="not found"):
        await reopen_closure(test_db, 999999)


async def test_seed_failure_leaves_nothing_and_rerun_seeds_all(test_db, bookmobile_branch):
    real = seed_module.repeat_visits
    calls = 0

    async def flaky(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise RuntimeError("boom")
        return await real(*args, **kwargs)

    with patch.object(seed_module, "repeat_visits", flaky):
        with pytest.raises(RuntimeError, match="boom"):
            await seed_demo_stops(test_db)

    assert await _count(test_db, BookmobileStop) == 0
    assert await _count(test_db, BookmobileVisit) == 0

    counts = await seed_demo_stops(test_db)
    assert counts["stops"] == 5
    assert counts["branches_seeded"] == 1
    assert await _count(test_db, BookmobileStop) == 5
