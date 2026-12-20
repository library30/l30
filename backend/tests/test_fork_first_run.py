# SPDX-License-Identifier: AGPL-3.0-or-later
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from starlette.requests import Request

from app.core.first_boot import FirstBootMiddleware
from app.services.setup_progress_service import STEPS
from app.api.v1.setup.schemas import BrandingCreate, LibraryInfoCreate


@pytest.mark.asyncio
async def test_first_boot_allows_public_branding_reads_only():
    middleware = FirstBootMiddleware(MagicMock())
    app = MagicMock()
    app.state.setup_complete = False
    next_handler = AsyncMock(return_value="passed")
    with patch("app.core.first_boot.get_settings", return_value=MagicMock(demo_public=False)), \
         patch("app.core.first_boot.async_session_maker"), \
         patch("app.core.first_boot.is_setup_required", return_value=True):
        for method, path in [("GET", "/branding"), ("GET", "/branding/setup-status"),
                             ("PUT", "/branding"), ("GET", "/branding/private")]:
            request = Request(dict(type="http", headers=[], app=app, method=method, path="/api/v1" + path))
            result = await middleware.dispatch(request, next_handler)
            if method == "GET" and path in ("/branding", "/branding/setup-status"):
                assert result == "passed"
            else:
                assert result.status_code == 503


def test_staff_destinations():
    actions = {s.id: s.action for s in STEPS}
    assert actions["set_policies"] == "/staff/admin/circulation-policy"
    assert actions["first_checkout"] == "/staff/checkout/streamlined"


@pytest.mark.asyncio
async def test_wizard_saves_public_details():
    from app.api.v1.setup.router import save_branding, save_library_info
    db = MagicMock()
    db.execute = AsyncMock(return_value=MagicMock())
    db.commit = AsyncMock()
    with patch("app.api.v1.setup.router._upsert_library_branding") as save, \
         patch("app.api.v1.setup.router._write_branding_json"):
        await save_library_info(LibraryInfoCreate(name="Pines Library", code="Pines", address_line2="West Wing"), db)
        assert save.call_args.kwargs["library_short_name"] == "Pines"
        assert save.call_args.kwargs["address_line2"] == "West Wing"
        await save_branding(BrandingCreate(primary_color="#664433", accent_color="#337711", hero_subtitle="Come read"), db)
        assert save.call_args.kwargs["hero_subtitle"] == "Come read"


@pytest.mark.asyncio
async def test_distribution_creates_first_run_tables():
    # The ordinary test fixture creates every model, even tables skipped by
    # the distribution entrypoint. Check the SQL that real installs receive.
    from scripts.init_schema_async_raw_sql import extract_sql_from_models

    _, tables, _, _ = await extract_sql_from_models()
    generated = {name for name, _ in tables}
    required = {"users", "library_systems", "branches", "system_settings", "library_branding",
                "organization_features", "ai_configurations", "catalog_items", "item_copies",
                "circulation_policy", "checkouts"}
    assert required <= generated, required - generated
