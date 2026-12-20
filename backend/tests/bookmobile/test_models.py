# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
import importlib.util
import re
from datetime import date, time
from pathlib import Path

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from app.models.bookmobile import BookmobileStop, BookmobileVisit, BookmobileVisitStatus

MIGRATION = Path(__file__).resolve().parents[2] / "alembic" / "versions" / "bookmobile_stops_001.py"


def _visit(stop):
    return BookmobileVisit(
        stop_id=stop.id,
        visit_date=date(2026, 12, 20),
        start_time=time(10, 0),
        end_time=time(11, 0),
    )


async def test_stop_and_visit_roundtrip(test_db, stop):
    visit = _visit(stop)
    test_db.add(visit)
    await test_db.commit()
    await test_db.refresh(visit)
    assert visit.status == BookmobileVisitStatus.SCHEDULED == "scheduled"
    assert stop.is_active is True


async def test_duplicate_visit_slot_rejected(test_db, stop):
    test_db.add(_visit(stop))
    await test_db.commit()
    test_db.add(_visit(stop))
    with pytest.raises(IntegrityError):
        await test_db.commit()
    await test_db.rollback()


async def test_deleting_stop_deletes_visits(test_db, stop):
    test_db.add(_visit(stop))
    await test_db.commit()
    await test_db.delete(stop)
    await test_db.commit()
    rows = (await test_db.execute(select(BookmobileVisit))).scalars().all()
    assert rows == []


def _collect_migration_sql(monkeypatch):
    spec = importlib.util.spec_from_file_location("bookmobile_stops_001", MIGRATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    statements = []
    monkeypatch.setattr("alembic.op.execute", lambda sql: statements.append(str(sql)))
    mod.upgrade()
    return statements


async def test_migration_sql_runs_twice(test_db, monkeypatch):
    statements = _collect_migration_sql(monkeypatch)
    assert statements
    for _ in range(2):
        for sql in statements:
            await test_db.execute(text(sql))
        await test_db.commit()


def test_migration_index_names_match_model(monkeypatch):
    statements = _collect_migration_sql(monkeypatch)
    migration_indexes = {
        m.group(1)
        for sql in statements
        if (m := re.search(r"CREATE INDEX IF NOT EXISTS (\w+)", sql))
    }
    model_indexes = {i.name for i in BookmobileStop.__table__.indexes} | {
        i.name for i in BookmobileVisit.__table__.indexes
    }
    assert migration_indexes == model_indexes
