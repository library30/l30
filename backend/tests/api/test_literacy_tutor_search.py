# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""GET /literacy/tutors/search is staff-only and applies its filters.

It lists tutor user ids, so anonymous callers must be refused, and the
languages / specialization query params must actually narrow the result.
"""

import pytest

from app.models.literacy_tutor import TutorProfile

SEARCH = "/api/v1/literacy/tutors/search"


@pytest.mark.asyncio
async def test_tutor_search_refuses_anonymous_callers(client):
    resp = await client.get(SEARCH)
    assert resp.status_code == 401, resp.text


@pytest.mark.asyncio
async def test_tutor_search_filters_by_language(staff_client, test_db, test_staff, test_patron):
    test_db.add_all(
        [
            TutorProfile(user_id=test_staff.id, languages_spoken="English, Spanish"),
            TutorProfile(user_id=test_patron.id, languages_spoken="English"),
        ]
    )
    await test_db.commit()

    resp = await staff_client.get(SEARCH, params={"languages": "spanish"})

    assert resp.status_code == 200, resp.text
    assert [t["user_id"] for t in resp.json()] == [test_staff.id]


@pytest.mark.asyncio
async def test_tutor_search_filters_by_specialization(
    staff_client, test_db, test_staff, test_patron
):
    test_db.add_all(
        [
            TutorProfile(user_id=test_staff.id, specializations="GED math, citizenship"),
            TutorProfile(user_id=test_patron.id, specializations="ESOL conversation"),
        ]
    )
    await test_db.commit()

    resp = await staff_client.get(SEARCH, params={"specialization": "esol"})

    assert resp.status_code == 200, resp.text
    assert [t["user_id"] for t in resp.json()] == [test_patron.id]
