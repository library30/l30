# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
from datetime import date, datetime, time
from unittest.mock import AsyncMock, patch

import pytest

from app.models.bookmobile import BookmobileVisit, BookmobileVisitStatus
from app.models.organization_features import OrganizationFeatures
from app.services.organization_features_service import OrganizationFeaturesService

BASE = "/api/v1/bookmobile"
LIBRARY_TODAY = date(2027, 1, 1)

BOOKMOBILE_KEYS = {"id", "name", "phone", "stops"}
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
NEXT_VISIT_KEYS = {"visit_date", "start_time", "end_time"}
VISIT_KEYS = {
    "id",
    "visit_date",
    "start_time",
    "end_time",
    "status",
    "cancellation_reason",
    "stop",
    "bookmobile_id",
    "bookmobile_name",
}
LIST_KEYS = {"bookmobiles"}
SCHEDULE_KEYS = {"start", "end", "visits"}


@pytest.fixture(autouse=True)
def fixed_library_today():
    """Pin library-local "today" so the seeded 2027 dates never go stale."""
    with (
        patch(
            "app.services.bookmobile_service.library_today",
            AsyncMock(return_value=LIBRARY_TODAY),
        ),
        patch(
            "app.services.bookmobile_service.library_now",
            AsyncMock(return_value=datetime.combine(LIBRARY_TODAY, time(0, 0))),
        ),
    ):
        yield


async def _visits(test_db, stop):
    scheduled = BookmobileVisit(
        stop_id=stop.id, visit_date=date(2027, 1, 5), start_time=time(10), end_time=time(11)
    )
    canceled = BookmobileVisit(
        stop_id=stop.id,
        visit_date=date(2027, 1, 12),
        start_time=time(10),
        end_time=time(11),
        status=BookmobileVisitStatus.CANCELLED.value,
        cancellation_reason="Flat tire",
    )
    test_db.add_all([scheduled, canceled])
    await test_db.commit()


@pytest.mark.asyncio
async def test_public_reads_without_login(public_client, stop):
    assert (await public_client.get(BASE)).status_code == 200
    assert (await public_client.get(f"{BASE}/schedule")).status_code == 200


@pytest.mark.asyncio
async def test_schedule_default_range_starts_library_today(public_client):
    with patch(
        "app.services.bookmobile_service.library_today",
        AsyncMock(return_value=date(2026, 12, 15)),
    ):
        body = (await public_client.get(f"{BASE}/schedule")).json()
    assert body["start"] == "2026-12-15"
    assert body["end"] == "2027-01-11"


@pytest.mark.asyncio
async def test_schedule_range_over_366_days(public_client):
    resp = await public_client.get(f"{BASE}/schedule?start=2027-01-01&end=2028-01-03")
    assert resp.status_code == 422
    ok = await public_client.get(f"{BASE}/schedule?start=2027-01-01&end=2028-01-02")
    assert ok.status_code == 200


@pytest.mark.asyncio
async def test_schedule_end_before_start(public_client):
    resp = await public_client.get(f"{BASE}/schedule?start=2027-01-02&end=2027-01-01")
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_public_json_key_sets_exact(public_client, test_db, stop):
    await _visits(test_db, stop)
    listing = (await public_client.get(BASE)).json()
    schedule = (await public_client.get(f"{BASE}/schedule?start=2027-01-01&end=2027-01-31")).json()

    assert set(listing) == LIST_KEYS
    assert set(schedule) == SCHEDULE_KEYS
    assert [v["status"] for v in schedule["visits"]] == ["scheduled", "cancelled"]
    for bookmobile in listing["bookmobiles"]:
        assert set(bookmobile) == BOOKMOBILE_KEYS
        for s in bookmobile["stops"]:
            assert set(s) == STOP_KEYS | {"next_visit"}
            if s["next_visit"] is not None:
                assert set(s["next_visit"]) == NEXT_VISIT_KEYS
    assert any(s["next_visit"] for b in listing["bookmobiles"] for s in b["stops"])
    for visit in schedule["visits"]:
        assert set(visit) == VISIT_KEYS
        assert set(visit["stop"]) == STOP_KEYS


@pytest.mark.asyncio
async def test_patron_cannot_write(patron_client, bookmobile_branch):
    resp = await patron_client.post(
        f"{BASE}/stops", json={"branch_id": bookmobile_branch.id, "name": "X"}
    )
    assert resp.status_code == 403


@pytest.mark.asyncio
async def test_bookmobile_role_cannot_cancel(bookmobile_role_client, test_db, stop):
    await _visits(test_db, stop)
    resp = await bookmobile_role_client.post(f"{BASE}/visits/1/cancel", json={"reason": "x"})
    assert resp.status_code == 403


@pytest.mark.asyncio
async def test_staff_creates_stop_and_repeat(staff_client, bookmobile_branch):
    created = await staff_client.post(
        f"{BASE}/stops", json={"branch_id": bookmobile_branch.id, "name": "Library Park"}
    )
    assert created.status_code == 201
    stop_id = created.json()["id"]

    repeat = await staff_client.post(
        f"{BASE}/stops/{stop_id}/visits/repeat",
        json={
            "first_date": "2027-01-05",
            "last_date": "2027-01-26",
            "every_n_weeks": 1,
            "start_time": "10:00:00",
            "end_time": "11:00:00",
        },
    )
    assert repeat.status_code == 201
    assert repeat.json() == {"created": 4, "skipped": 0}

    visits = await staff_client.get(f"{BASE}/stops/{stop_id}/visits?from_date=2027-01-01")
    assert visits.status_code == 200
    assert len(visits.json()) == 4

    single = await staff_client.post(
        f"{BASE}/stops/{stop_id}/visits",
        json={"visit_date": "2027-02-02", "start_time": "10:00:00", "end_time": "11:00:00"},
    )
    assert single.status_code == 201
    cancel = await staff_client.post(
        f"{BASE}/visits/{single.json()['id']}/cancel", json={"reason": "Snow"}
    )
    assert cancel.json()["status"] == "cancelled"
    restore = await staff_client.post(f"{BASE}/visits/{single.json()['id']}/restore")
    assert restore.json()["status"] == "scheduled"

    cleared = await staff_client.delete(f"{BASE}/stops/{stop_id}/visits?from_date=2027-01-01")
    assert cleared.json() == {"deleted": 5}


@pytest.mark.asyncio
async def test_staff_deletes_stop(staff_client, stop):
    resp = await staff_client.delete(f"{BASE}/stops/{stop.id}")
    assert resp.status_code == 204
    assert (await staff_client.delete(f"{BASE}/stops/{stop.id}")).status_code == 404


@pytest.mark.asyncio
async def test_outreach_disabled_hides_everything(staff_client, test_db, bookmobile_branch):
    test_db.add(OrganizationFeatures(outreach_enabled=False))
    await test_db.commit()
    await OrganizationFeaturesService.invalidate_cache()
    try:
        assert (await staff_client.get(BASE)).status_code == 404
        resp = await staff_client.post(
            f"{BASE}/stops", json={"branch_id": bookmobile_branch.id, "name": "X"}
        )
        assert resp.status_code == 404
    finally:
        await OrganizationFeaturesService.invalidate_cache()
