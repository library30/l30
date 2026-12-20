# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""One-time demo data for bookmobile stops and dated visits.

Usage (inside the backend container, from /app):
    python scripts/seed_bookmobile_demo.py
    python scripts/seed_bookmobile_demo.py --delete-bookmobile-hours
    python scripts/seed_bookmobile_demo.py --reopen-closure ID

Every flag is optional and they combine. The stop seed always runs.
It skips any active bookmobile branch that already has stops, so it is safe
to run twice. Stops are fictional and get small coordinate offsets from the
branch (or the main branch), so the geocoder is never called.
"""

import argparse
import asyncio
import sys
from datetime import date, time, timedelta
from pathlib import Path

backend_path = Path(__file__).parent.parent
sys.path.insert(0, str(backend_path))

from sqlalchemy import delete, func, select  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: E402

from app.models.bookmobile import BookmobileStop, BookmobileVisit  # noqa: E402
from app.models.multi_branch import Branch, BranchHours, BranchStatus, BranchType  # noqa: E402
from app.models.user import User, UserRole  # noqa: E402
from app.schemas.bookmobile import VisitRepeatCreate  # noqa: E402
from app.services.bookmobile_service import library_today, repeat_visits  # noqa: E402
from app.services.emergency_operations_service import BuildingClosureService  # noqa: E402

VISIT_DAYS = 365

# (name, address, location notes, (lat, lon) offset in degrees, every N weeks, start, end)
DEMO_STOPS = [
    ("Riverside Senior Center", "120 Riverside Dr", "Parking lot, east side", (0.010, 0.006), 1,
     time(10, 0), time(11, 30)),
    ("Maple Street Elementary School", "45 Maple St", "Bus loop, before dismissal", (-0.008, 0.012), 2,
     time(13, 0), time(14, 30)),
    ("Grange Hall", "300 Mill Rd", "Gravel lot beside the hall", (0.014, -0.010), 4,
     time(9, 30), time(11, 0)),
    ("Lakeview Apartments", "88 Lakeview Ct", "Main entrance circle", (-0.012, -0.007), 2,
     time(15, 0), time(16, 30)),
    ("County Fairgrounds", "1 Fairgrounds Way", "Gate B", (0.004, 0.016), 4,
     time(11, 30), time(13, 0)),
]  # fmt: skip


def _first_weekday_on_or_after(start: date, weekday: int) -> date:
    return start + timedelta(days=(weekday - start.weekday()) % 7)


async def _anchor_point(db: AsyncSession, branch: Branch) -> tuple[float | None, float | None]:
    if branch.latitude is not None and branch.longitude is not None:
        return branch.latitude, branch.longitude
    main = (
        await db.execute(
            select(Branch)
            .where(
                Branch.library_system_id == branch.library_system_id,
                Branch.branch_type == BranchType.MAIN.value,
                Branch.latitude.is_not(None),
                Branch.longitude.is_not(None),
            )
            .order_by(Branch.id)
            .limit(1)
        )
    ).scalar_one_or_none()
    return (main.latitude, main.longitude) if main else (None, None)


async def _remove_stops(db: AsyncSession, stop_ids: list[int]) -> None:
    if not stop_ids:
        return
    await db.execute(delete(BookmobileVisit).where(BookmobileVisit.stop_id.in_(stop_ids)))
    await db.execute(delete(BookmobileStop).where(BookmobileStop.id.in_(stop_ids)))
    await db.commit()


async def seed_demo_stops(db: AsyncSession) -> dict[str, int]:
    """Give each active bookmobile branch without stops 5 stops and a year of visits."""
    counts = {"branches_seeded": 0, "branches_skipped": 0, "stops": 0, "visits": 0}
    today = await library_today(db)
    branches = (
        (
            await db.execute(
                select(Branch)
                .where(
                    Branch.branch_type == BranchType.BOOKMOBILE.value,
                    Branch.status == BranchStatus.ACTIVE.value,
                )
                .order_by(Branch.id)
            )
        )
        .scalars()
        .all()
    )
    for branch in branches:
        existing = await db.scalar(
            select(func.count(BookmobileStop.id)).where(BookmobileStop.branch_id == branch.id)
        )
        if existing:
            counts["branches_skipped"] += 1
            continue

        lat, lon = await _anchor_point(db, branch)
        created_ids: list[int] = []
        try:
            for order, (name, address, notes, offset, weeks, start, end) in enumerate(DEMO_STOPS):
                stop = BookmobileStop(
                    branch_id=branch.id,
                    name=name,
                    address_line1=address,
                    location_notes=notes,
                    latitude=None if lat is None else lat + offset[0],
                    longitude=None if lon is None else lon + offset[1],
                    display_order=order,
                )
                db.add(stop)
                await db.commit()
                await db.refresh(stop)
                created_ids.append(stop.id)
                counts["stops"] += 1

                # One weekday per stop (Mon-Fri) so the bookmobile is never at two stops on a day.
                first = _first_weekday_on_or_after(today, order % 5)
                result = await repeat_visits(
                    db,
                    stop.id,
                    VisitRepeatCreate(
                        first_date=first,
                        last_date=today + timedelta(days=VISIT_DAYS),
                        every_n_weeks=weeks,
                        start_time=start,
                        end_time=end,
                    ),
                    user_id=None,
                )
                counts["visits"] += result.created
        except BaseException:
            # repeat_visits commits on its own, so undo this branch by hand; a half-seeded
            # branch would otherwise be skipped as "already had stops" on the next run.
            await db.rollback()
            await _remove_stops(db, created_ids)
            raise
        counts["branches_seeded"] += 1
    return counts


async def delete_bookmobile_hours(db: AsyncSession) -> int:
    """Delete branch_hours rows for bookmobile branches only; other branches are untouched."""
    bookmobile_ids = select(Branch.id).where(Branch.branch_type == BranchType.BOOKMOBILE.value)
    result = await db.execute(delete(BranchHours).where(BranchHours.branch_id.in_(bookmobile_ids)))
    await db.commit()
    return result.rowcount or 0


async def reopen_closure(db: AsyncSession, closure_id: int) -> None:
    """End a building closure through the service's own end-closure path."""
    admin_id = await db.scalar(
        select(User.id)
        .where(User.role == UserRole.SUPER_ADMIN, User.is_active.is_(True))
        .order_by(User.id)
        .limit(1)
    )
    if admin_id is None:
        raise LookupError(
            "No active super_admin user found to record as the person who reopened it"
        )
    try:
        await BuildingClosureService.reopen_building(db, closure_id, updated_by_id=admin_id)
    except ValueError:
        await db.rollback()
        raise
    await db.commit()


async def _run(args: argparse.Namespace) -> int:
    from app.core.database import AsyncSessionLocal

    async with AsyncSessionLocal() as db:
        counts = await seed_demo_stops(db)
        print(
            f"Seeded {counts['branches_seeded']} bookmobile branch(es): "
            f"{counts['stops']} stops, {counts['visits']} visits "
            f"({counts['branches_skipped']} skipped, already had stops)"
        )
        if args.delete_bookmobile_hours:
            print(f"Deleted {await delete_bookmobile_hours(db)} bookmobile branch_hours row(s)")
        if args.reopen_closure is not None:
            try:
                await reopen_closure(db, args.reopen_closure)
            except (ValueError, LookupError) as exc:
                print(f"ERROR: {exc}", file=sys.stderr)
                return 1
            print(f"Ended building closure {args.reopen_closure}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Seed demo bookmobile stops and visits.")
    parser.add_argument(
        "--reopen-closure", type=int, metavar="ID", help="end this building closure"
    )
    parser.add_argument(
        "--delete-bookmobile-hours",
        action="store_true",
        help="delete branch_hours rows for bookmobile branches",
    )
    return asyncio.run(_run(parser.parse_args()))


if __name__ == "__main__":
    sys.exit(main())
