# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Public iCal feed routes for events."""

from app.core.branding import branding
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from ...core.config import get_settings
from ...core.database import get_db
from ...models.event import Event
from .event_calendar import (
    escape_ical as _ical_escape,
    fold_ical as _ical_fold,
    format_utc as _format_utc,
)


router = APIRouter()


# ---------------------------------------------------------------------------
# Public iCal subscription feed
# ---------------------------------------------------------------------------


@router.get("/calendar.ics")
async def events_ical_feed(
    request: Request,
    branch: int | None = Query(None, description="Filter by hosting branch id"),
    audience: str | None = Query(None, description="Filter by audience"),
    limit: int = Query(200, ge=1, le=500, description="Max events to include"),
    db: AsyncSession = Depends(get_db),
) -> Response:
    """Public, subscribable iCal feed of upcoming published events.

    Mountable in Google Calendar / Apple Calendar / Outlook. Returns a single
    VCALENDAR with one VEVENT per published, upcoming event (with a 1-day tail
    so freshly-finished events remain discoverable, capped 6 months ahead).
    """
    settings = get_settings()
    site_url = settings.frontend_url.rstrip("/")
    parsed = urlparse(site_url)
    host = parsed.hostname or "localhost"

    now = datetime.now(timezone.utc)
    lower_bound = now - timedelta(days=1)
    upper_bound = now + timedelta(days=183)  # ~6 months

    query = (
        select(Event)
        .where(Event.is_published == True)  # noqa: E712
        .where(Event.start_time >= lower_bound)
        .where(Event.start_time <= upper_bound)
        .order_by(Event.start_time.asc())
        .limit(limit)
    )
    if audience:
        query = query.where(Event.audience == audience)
    if branch is not None:
        query = query.where(Event.branch_id == branch)

    result = await db.execute(query)
    events = result.scalars().all()

    dtstamp = _format_utc(now)
    lines: list[str] = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//L30 Community Library//Events//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        f"X-WR-CALNAME:{_ical_escape('L30 Library Events')}",
        "X-WR-TIMEZONE:UTC",
    ]

    for event in events:
        start = event.start_time
        if event.end_time:
            end = event.end_time
        else:
            # Default to 1-hour duration if end_time is null.
            end = (start if start.tzinfo else start.replace(tzinfo=timezone.utc)) + timedelta(
                hours=1
            )

        last_modified = (
            getattr(event, "updated_at", None) or getattr(event, "created_at", None) or now
        )
        url = f"{site_url}/events/detail/{event.id}"

        categories: list[str] = []
        if event.tags:
            categories.extend(t for t in event.tags if t)
        if event.category:
            categories.append(event.category)

        ev_lines: list[str] = [
            "BEGIN:VEVENT",
            f"UID:event-{event.id}@{host}",
            f"DTSTAMP:{dtstamp}",
            f"DTSTART:{_format_utc(start)}",
            f"DTEND:{_format_utc(end)}",
            f"SUMMARY:{_ical_escape(event.title)}",
            "STATUS:CONFIRMED",
            f"URL:{url}",
            f"LAST-MODIFIED:{_format_utc(last_modified)}",
        ]
        if event.description:
            ev_lines.append(f"DESCRIPTION:{_ical_escape(event.description)}")
        # Prefer physical location; fall back to virtual link if virtual.
        loc = event.location or (event.virtual_link if event.is_virtual else None)
        if loc:
            ev_lines.append(f"LOCATION:{_ical_escape(loc)}")
        if categories:
            # Per RFC 5545, CATEGORIES is a comma-separated list of escaped TEXT values.
            ev_lines.append("CATEGORIES:" + ",".join(_ical_escape(c) for c in categories))
        ev_lines.append("END:VEVENT")
        lines.extend(ev_lines)

    lines.append("END:VCALENDAR")

    folded = "\r\n".join(_ical_fold(line) for line in lines) + "\r\n"

    return Response(
        content=folded,
        media_type="text/calendar; charset=utf-8",
        headers={
            "Content-Disposition": 'inline; filename="library-events.ics"',
            "Cache-Control": "public, max-age=900",
        },
    )


@router.get("/{event_id}/calendar.ics")
async def event_ical(
    event_id: int,
    db: AsyncSession = Depends(get_db),
) -> Response:
    """Single-event .ics download (RFC 5545)."""
    result = await db.execute(
        select(Event).where(Event.id == event_id).where(Event.is_published == True)  # noqa: E712
    )
    event = result.scalar_one_or_none()
    if not event:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Event not found")

    settings = get_settings()
    site_url = settings.frontend_url.rstrip("/")
    parsed = urlparse(site_url)
    host = parsed.hostname or "localhost"
    now = datetime.now(timezone.utc)

    start = event.start_time
    end = event.end_time or (
        (start if start.tzinfo else start.replace(tzinfo=timezone.utc)) + timedelta(hours=1)
    )
    last_modified = getattr(event, "updated_at", None) or getattr(event, "created_at", None) or now
    url = f"{site_url}/events/detail/{event.id}"

    lines: list[str] = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//L30 Community Library//Events//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        "BEGIN:VEVENT",
        f"UID:event-{event.id}@{host}",
        f"DTSTAMP:{_format_utc(now)}",
        f"DTSTART:{_format_utc(start)}",
        f"DTEND:{_format_utc(end)}",
        f"SUMMARY:{_ical_escape(event.title)}",
        "STATUS:CONFIRMED",
        f"URL:{url}",
        f"LAST-MODIFIED:{_format_utc(last_modified)}",
    ]
    if event.description:
        lines.append(f"DESCRIPTION:{_ical_escape(event.description)}")
    loc = event.location or (event.virtual_link if event.is_virtual else None)
    if loc:
        lines.append(f"LOCATION:{_ical_escape(loc)}")
    lines.append(
        f"ORGANIZER;CN={_ical_escape(branding.library_name)}:mailto:{branding.contact_email}"
    )
    lines.append("END:VEVENT")
    lines.append("END:VCALENDAR")

    folded = "\r\n".join(_ical_fold(line) for line in lines) + "\r\n"
    return Response(
        content=folded,
        media_type="text/calendar; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="event-{event.id}.ics"',
            "Cache-Control": "public, max-age=300, stale-while-revalidate=600",
        },
    )


@router.get("/series/{series_id}/calendar.ics")
async def series_ical(
    series_id: str,
    db: AsyncSession = Depends(get_db),
) -> Response:
    """Multi-event .ics: all upcoming events that belong to one series_id."""
    now = datetime.now(timezone.utc)
    result = await db.execute(
        select(Event)
        .where(Event.series_id == series_id)
        .where(Event.is_published == True)  # noqa: E712
        .where(Event.start_time >= now - timedelta(days=1))
        .order_by(Event.start_time.asc())
    )
    events = result.scalars().all()
    if not events:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Series not found")

    settings = get_settings()
    site_url = settings.frontend_url.rstrip("/")
    parsed = urlparse(site_url)
    host = parsed.hostname or "localhost"

    dtstamp = _format_utc(now)
    lines: list[str] = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//L30 Community Library//Events//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        f"X-WR-CALNAME:{_ical_escape(f'L30 Library Series {series_id}')}",
    ]
    for ev in events:
        start = ev.start_time
        end = ev.end_time or (
            (start if start.tzinfo else start.replace(tzinfo=timezone.utc)) + timedelta(hours=1)
        )
        url = f"{site_url}/events/detail/{ev.id}"
        lines.append("BEGIN:VEVENT")
        lines.append(f"UID:event-{ev.id}@{host}")
        lines.append(f"DTSTAMP:{dtstamp}")
        lines.append(f"DTSTART:{_format_utc(start)}")
        lines.append(f"DTEND:{_format_utc(end)}")
        lines.append(f"SUMMARY:{_ical_escape(ev.title)}")
        lines.append("STATUS:CONFIRMED")
        lines.append(f"URL:{url}")
        if ev.description:
            lines.append(f"DESCRIPTION:{_ical_escape(ev.description)}")
        loc = ev.location or (ev.virtual_link if ev.is_virtual else None)
        if loc:
            lines.append(f"LOCATION:{_ical_escape(loc)}")
        lines.append("END:VEVENT")
    lines.append("END:VCALENDAR")

    folded = "\r\n".join(_ical_fold(line) for line in lines) + "\r\n"
    return Response(
        content=folded,
        media_type="text/calendar; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="series-{series_id}.ics"',
            "Cache-Control": "public, max-age=300, stale-while-revalidate=600",
        },
    )
