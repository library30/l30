# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The public events feeds must reach events_feeds, not GET /events/{event_id}.

events.router's /{event_id} path has no int convertor, so it matches any single
segment. While events_feeds was included after it in registry.py, /feed.ics and
/feed.rss resolved to get_event and returned 422 (event_id int parse).
"""

import pytest


@pytest.mark.asyncio
async def test_events_ical_feed_is_served(client):
    resp = await client.get("/api/v1/events/feed.ics")
    assert resp.status_code == 200, resp.text
    assert resp.headers["content-type"].startswith("text/calendar")
    assert resp.text.startswith("BEGIN:VCALENDAR")


@pytest.mark.asyncio
async def test_events_rss_feed_is_served(client):
    resp = await client.get("/api/v1/events/feed.rss")
    assert resp.status_code == 200, resp.text
    assert resp.headers["content-type"].startswith("application/rss+xml")
    assert '<rss version="2.0">' in resp.text
