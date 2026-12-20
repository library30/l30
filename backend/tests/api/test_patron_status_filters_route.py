# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""GET /staff/patrons/status-filters must reach its own handler.

GET /staff/patrons/{patron_id} was registered first without an int
convertor, so "status-filters" was parsed as a patron id and returned 422.
"""

import pytest


@pytest.mark.asyncio
async def test_status_filters_returns_the_three_filter_options(staff_client):
    resp = await staff_client.get("/api/v1/staff/patrons/status-filters")

    assert resp.status_code == 200, resp.text
    assert [f["key"] for f in resp.json()] == ["all", "active", "blocked"]
