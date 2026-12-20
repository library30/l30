# SPDX-License-Identifier: AGPL-3.0-or-later
import asyncio
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from xml.etree import ElementTree

from app.api.v1 import seo_meta
from app.api.v1.catalog import opds

library = SimpleNamespace(library_name="Arts & Books", frontend_url="https://cedar.example/")


def test_board_organizer(monkeypatch):
    monkeypatch.setattr(seo_meta, "get_settings", lambda: library)
    meeting = SimpleNamespace(
        start_time=None, end_time=None, scheduled_date=datetime(2027, 1, 1),
        title="Board meeting", is_cancelled=False, is_virtual=False,
        location=None, description=None,
    )
    organizer = seo_meta._meeting_event_jsonld(meeting)["organizer"]
    assert organizer["name"] == library.library_name
    assert organizer["url"] == "https://cedar.example"


def test_catalog_defaults_and_explicit_override(monkeypatch):
    monkeypatch.setattr(opds, "get_settings", lambda: library)
    rows = MagicMock()
    rows.scalars.return_value.all.return_value = []
    db = SimpleNamespace(execute=AsyncMock(return_value=rows))
    for override in [None, "https://reader.example"]:
        response = asyncio.run(opds.get_opds_catalog(base_url=override, db=db))
        feed = ElementTree.fromstring(response.body)
        assert feed.findtext("{*}author/{*}name") == library.library_name
        assert feed.findtext("{*}author/{*}uri") == (override or "https://cedar.example")


def test_public_branding_defaults(monkeypatch, tmp_path):
    import json
    from app.core import branding as config

    public = tmp_path / "branding.json"
    public.write_text(json.dumps({
        "library_name": "File default",
        "contact_email": "desk@cedar.example",
    }))
    monkeypatch.setattr(config, "Path", lambda path: public)
    monkeypatch.setenv("LIBRARY_NAME", library.library_name)
    monkeypatch.delenv("CONTACT_EMAIL", raising=False)
    settings = config.BrandingSettings(_env_file=None)
    assert settings.library_name == library.library_name
    assert settings.contact_email == "desk@cedar.example"
