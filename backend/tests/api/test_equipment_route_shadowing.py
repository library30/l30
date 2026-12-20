# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Literal /equipment paths must reach their own handlers, not /{equipment_id}.

GET /{equipment_id} and GET /{equipment_id}/maintenance had no int convertor, so
they matched /catalog, /alerts, /agreements and /reports/maintenance first:
anonymous catalog requests got 401 (get_equipment requires login) and logged-in
requests got 422 on the equipment_id int parse.
"""

import pytest


@pytest.mark.asyncio
async def test_anonymous_catalog_reaches_catalog_handler(client):
    resp = await client.get("/api/v1/equipment/catalog")
    assert resp.status_code == 200, resp.text


@pytest.mark.asyncio
async def test_staff_alerts_reaches_alerts_handler(staff_client):
    resp = await staff_client.get("/api/v1/equipment/alerts")
    assert resp.status_code == 200, resp.text


@pytest.mark.asyncio
async def test_agreements_reaches_agreements_handler(staff_client):
    resp = await staff_client.get("/api/v1/equipment/agreements")
    assert resp.status_code == 200, resp.text
    assert resp.json()["has_valid_agreement"] is False


@pytest.mark.asyncio
async def test_staff_maintenance_report_reaches_report_handler(staff_client):
    resp = await staff_client.get("/api/v1/equipment/reports/maintenance")
    assert resp.status_code == 200, resp.text


@pytest.mark.asyncio
async def test_numeric_equipment_id_still_reaches_get_equipment(staff_client):
    resp = await staff_client.get("/api/v1/equipment/999999")
    assert resp.status_code == 404, resp.text
