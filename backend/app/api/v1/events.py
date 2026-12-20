# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
from typing import Optional
from app.core.logging import get_logger
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ...core.config import get_settings

logger = get_logger(__name__)

from ...core.database import get_db
from ...core.pagination import PaginationParams, calculate_total_pages
from ...core.exceptions import InternalServerError
from ...core.error_codes import ErrorCode
from ...core.shortcuts import get_or_404
from ...core.rate_limit import limiter
from ...core.turnstile import verify_turnstile
from ...models.event import Event
from ...models.event_registration import EventRegistration, EventRegistrationStatus
from ...models.event_review import EventReview, ReviewModerationStatus
from ...models.user import User
from ...schemas.common import PaginatedResponse, PaginationInfo
from ...schemas.event import (
    EventBulkCreateDryRunResponse,
    EventBulkCreateRequest,
    EventBulkCreateResponse,
    EventBulkInstancePreview,
    EventCreate,
    EventResponse,
    EventUpdate,
    EventWithStats,
    RelatedEventsResponse,
)
from ...schemas.event_registration import RegistrationCreate, RegistrationResponse
from dateutil.rrule import rrulestr
from ...services.event_recurrence import expand_event_instances
from .auth import get_optional_user
from .dependencies import require_staff
from app.services.notifications.types import NotificationType as NType
from .event_helpers import (
    branch_names_by_id as _branch_names_by_id,
    ensure_aware_start as _ensure_aware_start,
    normalize_email,
    send_event_email as _send_event_email,
)
from .event_calendar import fold_ical as _ical_fold  # noqa: F401  re-exported
from .event_waitlist_routes import router as event_waitlist_router
from .event_registration_routes import router as event_registration_router
from .event_review_routes import router as event_review_router
from .event_ical_routes import router as event_ical_router

router = APIRouter(prefix="/events", tags=["events"])
router.include_router(event_registration_router)
router.include_router(event_review_router)
router.include_router(event_ical_router)


@router.get("/tags", response_model=list[str])
@limiter.limit("60/minute")
async def list_event_tags(
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    """Get all unique tags used across published events."""
    # Get all unique tags from published events using PostgreSQL unnest
    result = await db.execute(
        select(func.unnest(Event.tags))
        .where(Event.is_published == True)
        .where(Event.tags.isnot(None))
        .distinct()
    )
    tags = [row[0] for row in result.all() if row[0]]
    return sorted(tags)


@router.get("/categories", response_model=list[str])
@limiter.limit("60/minute")
async def list_event_categories(
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    """Get all unique categories used across published events."""
    result = await db.execute(
        select(Event.category)
        .where(Event.is_published == True)
        .where(Event.category.isnot(None))
        .distinct()
    )
    categories = [row[0] for row in result.all() if row[0]]
    return sorted(categories)


@router.get("/audiences", response_model=list[str])
@limiter.limit("60/minute")
async def list_event_audiences(
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    """Get all unique audiences used across published events."""
    result = await db.execute(
        select(Event.audience)
        .where(Event.is_published == True)
        .where(Event.audience.isnot(None))
        .distinct()
    )
    audiences = [row[0] for row in result.all() if row[0]]
    return sorted(audiences)


@router.get("/sitemap-events.xml", include_in_schema=False)
async def events_sitemap(db: AsyncSession = Depends(get_db)) -> Response:
    """sitemap.xml entries for published, upcoming, non-recurring events.

    Referenced from the static sitemap index (frontend/public/sitemap.xml).
    Excludes recurring parents and override children — each expanded instance
    is not a stable URL (see _published_upcoming_events in seo_meta.py for the
    same rationale). Caps at 200 future events to keep the response bounded.
    """
    settings = get_settings()
    base = settings.frontend_url.rstrip("/")
    now = datetime.now(timezone.utc)

    stmt = (
        select(Event)
        .where(Event.is_published == True)  # noqa: E712
        .where(Event.start_time >= now)
        .where(Event.recurrence_rule.is_(None))
        .where(Event.parent_event_id.is_(None))
        .order_by(Event.start_time)
        .limit(200)
    )
    result = await db.execute(stmt)
    events = result.scalars().all()

    lines: list[str] = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">',
    ]
    for ev in events:
        # lastmod: use updated_at when available (TimestampMixin), else start_time
        lastmod_dt = getattr(ev, "updated_at", None) or ev.start_time
        lastmod = lastmod_dt.date().isoformat() if lastmod_dt else now.date().isoformat()
        lines.append("  <url>")
        lines.append(f"    <loc>{base}/events/detail/{ev.id}</loc>")
        lines.append(f"    <lastmod>{lastmod}</lastmod>")
        lines.append("    <changefreq>weekly</changefreq>")
        lines.append("    <priority>0.6</priority>")
        lines.append("  </url>")
    lines.append("</urlset>")
    body = "\n".join(lines) + "\n"

    return Response(
        content=body,
        media_type="application/xml; charset=utf-8",
        headers={"Cache-Control": "public, max-age=1800"},
    )


# Accessibility provisions a patron can filter the events list by. The
# query-param token is the Event column name; the explicit whitelist keeps
# an `accessibility=` value from reaching an arbitrary model attribute.
_ACCESSIBILITY_FILTER_COLUMNS = {
    "wheelchair_accessible": Event.wheelchair_accessible,
    "asl_provided": Event.asl_provided,
    "captioning_provided": Event.captioning_provided,
    "assistive_listening": Event.assistive_listening,
    "sensory_friendly": Event.sensory_friendly,
    "large_print_available": Event.large_print_available,
}


@router.get("", response_model=PaginatedResponse[EventWithStats])
@limiter.limit("60/minute")
async def list_events(
    request: Request,
    response: Response,
    upcoming: bool = Query(True, description="Only show upcoming events"),
    category: str | None = Query(None),
    audience: str | None = Query(None),
    audiences: list[str] | None = Query(
        None,
        description=(
            "Filter by one or more audiences (OR semantics). When supplied, "
            "overrides the singular `audience` param. Repeat the query "
            "parameter: `?audiences=children&audiences=teens`."
        ),
    ),
    tag: str | None = Query(None, description="Filter by tag"),
    featured_only: bool = Query(False, description="Only show featured events"),
    series_id: str | None = Query(None, description="Filter by series ID"),
    search: str | None = Query(None, description="Search in title and description"),
    expand_recurrence: bool = Query(
        False,
        description=(
            "If true, events with a recurrence_rule are expanded into virtual "
            "instances within a 183-day horizon (matches the iCal feed). "
            "Pagination still applies to the BASE event list before expansion, "
            "so one recurring parent may yield many response rows."
        ),
    ),
    starts_after: datetime | None = Query(
        None,
        description=(
            "Only events whose start_time is at or after this instant "
            "(ISO 8601). AND-combined with `upcoming` and `starts_before`."
        ),
    ),
    starts_before: datetime | None = Query(
        None,
        description=(
            "Only events whose start_time is at or before this instant "
            "(ISO 8601). Paired with `starts_after` to express the time-window "
            "quick filters (today / this weekend / next 7 days)."
        ),
    ),
    drop_in: bool = Query(
        False,
        description="If true, only drop-in events (no registration required).",
    ),
    accessibility: list[str] | None = Query(
        None,
        description=(
            "Filter to events providing ALL listed accessibility provisions "
            "(AND semantics). Repeat the param: "
            "`?accessibility=wheelchair_accessible&accessibility=asl_provided`. "
            "Unknown tokens are ignored."
        ),
    ),
    branch_ids: list[int] | None = Query(
        None,
        description=(
            "Filter by hosting branch (OR semantics, like `audiences`). "
            "Repeat the param: `?branch_ids=1&branch_ids=2`. Events with no "
            "branch assigned are excluded when this filter is active."
        ),
    ),
    languages: list[str] | None = Query(
        None,
        description=(
            "Filter by program language (OR semantics, like `audiences`). "
            "Values are ISO 639-1 codes matched against `event_language`. "
            "Repeat the param: `?languages=es&languages=zh`."
        ),
    ),
    pagination: PaginationParams = Depends(),
    db: AsyncSession = Depends(get_db),
) -> PaginatedResponse[EventWithStats]:
    """List published events, optionally expanding recurring events into instances.

    Pagination note: page/per_page apply to the BASE Event rows. When
    `expand_recurrence=true`, each recurring parent in the page is replaced by
    its expanded virtual instances, so the response `data` length can exceed
    `per_page`. `pagination.total` still reflects the count of base rows, not
    of expanded instances.

    Virtual instances have `id=None`, `is_virtual_instance=True`, and the
    parent's PK in `parent_event_id`. See EventWithStats docstring for the
    convention; see app/services/event_recurrence.py for the expander.
    """
    query = select(Event).where(Event.is_published == True)
    count_query = select(func.count(Event.id)).where(Event.is_published == True)

    if upcoming:
        now = datetime.now(timezone.utc)
        query = query.where(Event.start_time >= now)
        count_query = count_query.where(Event.start_time >= now)

    if category:
        query = query.where(Event.category == category)
        count_query = count_query.where(Event.category == category)

    if audiences:
        # Multi-select OR: match any audience in the list.
        query = query.where(Event.audience.in_(audiences))
        count_query = count_query.where(Event.audience.in_(audiences))
    elif audience:
        query = query.where(Event.audience == audience)
        count_query = count_query.where(Event.audience == audience)

    if tag:
        # Filter by tag - uses PostgreSQL array contains operator
        query = query.where(Event.tags.any(tag))
        count_query = count_query.where(Event.tags.any(tag))

    if featured_only:
        query = query.where(Event.is_featured == True)
        count_query = count_query.where(Event.is_featured == True)

    if series_id:
        query = query.where(Event.series_id == series_id)
        count_query = count_query.where(Event.series_id == series_id)

    if search:
        # Case-insensitive search in title and description
        search_pattern = f"%{search}%"
        search_filter = or_(
            Event.title.ilike(search_pattern), Event.description.ilike(search_pattern)
        )
        query = query.where(search_filter)
        count_query = count_query.where(search_filter)

    if starts_after:
        query = query.where(Event.start_time >= starts_after)
        count_query = count_query.where(Event.start_time >= starts_after)

    if starts_before:
        query = query.where(Event.start_time <= starts_before)
        count_query = count_query.where(Event.start_time <= starts_before)

    if drop_in:
        # A "drop-in" event is one that needs no registration — the same
        # semantic the EventCard registration pill already uses.
        query = query.where(Event.registration_required == False)
        count_query = count_query.where(Event.registration_required == False)

    if languages:
        # OR semantics, mirroring `audiences`: match any requested language.
        query = query.where(Event.event_language.in_(languages))
        count_query = count_query.where(Event.event_language.in_(languages))

    if branch_ids:
        # OR semantics, mirroring `audiences`: match any requested branch.
        query = query.where(Event.branch_id.in_(branch_ids))
        count_query = count_query.where(Event.branch_id.in_(branch_ids))

    if accessibility:
        # AND semantics: an event must provide EVERY requested provision.
        # Unknown tokens are skipped (the column map is the whitelist) so a
        # stale client cannot 500 the list endpoint.
        for token in accessibility:
            column = _ACCESSIBILITY_FILTER_COLUMNS.get(token)
            if column is not None:
                query = query.where(column == True)
                count_query = count_query.where(column == True)

    total_result = await db.execute(count_query)
    total = total_result.scalar() or 0

    # Sort by featured status first (featured events come first), then by start time
    query = (
        query.offset(pagination.offset)
        .limit(pagination.limit)
        .order_by(Event.is_featured.desc(), Event.start_time)
    )

    result = await db.execute(query)
    events = result.scalars().all()

    # Get registration counts for each event
    event_ids = [e.id for e in events]
    reg_counts = {}
    if event_ids:
        count_result = await db.execute(
            select(EventRegistration.event_id, func.count(EventRegistration.id))
            .where(EventRegistration.event_id.in_(event_ids))
            .where(EventRegistration.status == EventRegistrationStatus.CONFIRMED.value)
            .group_by(EventRegistration.event_id)
        )
        reg_counts = dict(count_result.all())

    # Get average ratings for past events (only approved, non-removed reviews).
    # Coerce naive starts to UTC: SQLite (test fallback) drops tzinfo on read
    # round-trips even when the column is DateTime(timezone=True), so the
    # comparison with `now` would otherwise TypeError.
    now = datetime.now(timezone.utc)
    past_event_ids = [e.id for e in events if _ensure_aware_start(e.start_time) < now]
    avg_ratings = {}
    review_counts = {}
    if past_event_ids:
        rating_result = await db.execute(
            select(EventReview.event_id, func.avg(EventReview.rating), func.count(EventReview.id))
            .where(EventReview.event_id.in_(past_event_ids))
            .where(EventReview.moderation_status == ReviewModerationStatus.APPROVED.value)
            .where(EventReview.is_removed == 0)
            .group_by(EventReview.event_id)
        )
        for row in rating_result.all():
            avg_ratings[row[0]] = round(float(row[1]), 1)
            review_counts[row[0]] = row[2]

    # 183 days matches the iCal feed horizon (PR #555); rationale: prevents
    # runaway expansion of unbounded RRULEs while still covering ~6 months.
    expansion_window_end = datetime.now(timezone.utc) + timedelta(days=183)

    branch_names = await _branch_names_by_id(db, {e.branch_id for e in events})

    items: list[EventWithStats] = []
    for e in events:
        reg_count = reg_counts.get(e.id, 0)
        spots_remaining = None
        if e.max_attendees:
            spots_remaining = max(0, e.max_attendees - reg_count)

        base_payload = EventResponse.model_validate(e).model_dump()
        base_payload["branch_name"] = branch_names.get(e.branch_id)

        # When expand_recurrence is on AND this row has an RRULE, replace it
        # with its virtual instances. Otherwise it passes through unchanged.
        # ID convention for virtual instances: id=None + is_virtual_instance=True
        # + parent_event_id=<parent PK>. Chosen over a string composite id
        # because EventResponse.id is typed `int` upstream; making it Optional
        # only on EventWithStats keeps the contract change scoped to this list
        # endpoint, and consumers already know `parent_event_id`.
        if expand_recurrence and e.recurrence_rule:
            instances = expand_event_instances(e, expansion_window_end)
            for inst in instances:
                inst_payload = dict(base_payload)
                inst_payload["id"] = None
                inst_payload["parent_event_id"] = inst["parent_event_id"]
                inst_payload["start_time"] = inst["start_time"]
                inst_payload["end_time"] = inst["end_time"]
                # recurrence_rule is intentionally kept on each instance so
                # consumers can still identify the source rule, but instances
                # themselves are not further expandable (id=None).
                items.append(
                    EventWithStats(
                        **inst_payload,
                        is_virtual_instance=True,
                        registration_count=reg_count,
                        spots_remaining=spots_remaining,
                        average_rating=avg_ratings.get(e.id),
                        review_count=review_counts.get(e.id, 0),
                    )
                )
        else:
            items.append(
                EventWithStats(
                    **base_payload,
                    registration_count=reg_count,
                    spots_remaining=spots_remaining,
                    average_rating=avg_ratings.get(e.id),
                    review_count=review_counts.get(e.id, 0),
                )
            )

    # When expansion is active, ensure the combined list is ordered by
    # start_time (the base query ordered by featured-then-start, but post-
    # expansion the virtual instances need to be re-sorted into place).
    if expand_recurrence:
        items.sort(key=lambda it: _ensure_aware_start(it.start_time))

    # Cache-Control: the anonymous public events list is identical for all
    # anonymous viewers, so promote it to a CDN-cacheable response when there
    # is no Authorization header. CachingHeadersMiddleware only sets headers
    # when none exist, so this assignment wins. SWR=600 lets edges serve a
    # stale list for 10 minutes while revalidating in the background.
    if "authorization" not in {k.lower() for k in request.headers.keys()}:
        response.headers["Cache-Control"] = "public, max-age=300, stale-while-revalidate=600"

    total_pages = calculate_total_pages(total, pagination.page_size)
    return PaginatedResponse(
        data=items,
        pagination=PaginationInfo(
            page=pagination.page,
            per_page=pagination.page_size,
            total=total,
            total_pages=total_pages,
            has_next=pagination.page < total_pages,
            has_previous=pagination.page > 1,
        ),
    )


@router.post(
    "/bulk-from-recurrence",
    status_code=status.HTTP_201_CREATED,
)
async def bulk_create_recurring_events(
    payload: EventBulkCreateRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Bulk-create a recurring series as a parent event + N real child rows.

    Each occurrence becomes its own ``events`` row with ``parent_event_id``
    set so it has independent registrations, capacity, accommodations, and
    can be edited or cancelled in isolation. The parent stores the RRULE;
    the children store ``recurrence_rule=NULL``.

    Caps:
      - Hard ceiling of 52 child rows per call.
      - Horizon ceiling of +366 days from "now" even if the rule's UNTIL is
        further out. Callers wanting more must split into multiple calls.

    ``dry_run=true`` returns the expansion preview (count + dates) without
    persisting.

    NOTE on route placement: this route is registered BEFORE
    ``GET /{event_id}`` so the literal ``/bulk-from-recurrence`` path is
    not shadowed by the ``/{event_id}`` int-parser.
    """
    # 1. Validate the RRULE parses cleanly. dateutil raises ValueError for
    #    malformed rules; surface as 422 instead of leaking a 500.
    try:
        rrulestr(payload.recurrence_rule, dtstart=payload.start_time)
    except (ValueError, TypeError) as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Invalid recurrence_rule: {exc}",
        ) from exc

    # 2. Build a TRANSIENT (non-persisted) Event purely to feed
    #    expand_event_instances. We do NOT add this to the session.
    transient_parent = Event(
        title=payload.title,
        start_time=payload.start_time,
        end_time=payload.end_time,
        recurrence_rule=payload.recurrence_rule,
        location=payload.location,
        description=payload.description,
        is_virtual=payload.is_virtual or False,
        virtual_link=payload.virtual_link,
        category=payload.category,
        audience=payload.audience,
    )

    horizon = datetime.now(timezone.utc) + timedelta(days=366)
    instances = expand_event_instances(transient_parent, window_end=horizon)

    # 3. Enforce the 52-child cap.
    if len(instances) > 52:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                f"Recurrence expands to {len(instances)} occurrences within the "
                "366-day horizon; the bulk-create cap is 52. Use a shorter range "
                "or split into multiple calls."
            ),
        )

    if not instances:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Recurrence produced zero occurrences within the 366-day horizon.",
        )

    # 4. Dry-run short-circuit: preview only, no writes.
    if payload.dry_run:
        previews = [
            EventBulkInstancePreview(start_time=i["start_time"], end_time=i["end_time"])
            for i in instances
        ]
        return EventBulkCreateDryRunResponse(
            count=len(previews),
            first_start=previews[0].start_time if previews else None,
            last_start=previews[-1].start_time if previews else None,
            instances=previews,
        )

    # 5. Real create — atomic. AsyncSession.commit() rolls back the pending
    #    parent + children if any insert fails.
    inherited = payload.model_dump(
        exclude={"recurrence_rule", "dry_run", "start_time", "end_time", "parent_event_id"}
    )

    parent = Event(
        **inherited,
        start_time=payload.start_time,
        end_time=payload.end_time,
        recurrence_rule=payload.recurrence_rule,
    )
    db.add(parent)

    try:
        await db.flush()  # assigns parent.id without committing.

        children: list[Event] = []
        for inst in instances:
            child = Event(
                **inherited,
                start_time=inst["start_time"],
                end_time=inst["end_time"],
                recurrence_rule=None,
                parent_event_id=parent.id,
            )
            db.add(child)
            children.append(child)

        await db.flush()
        await db.commit()
    except HTTPException:
        await db.rollback()
        raise
    except Exception:
        await db.rollback()
        logger.exception("Failed to bulk-create recurring events")
        raise InternalServerError(code=ErrorCode.DATABASE_ERROR) from None

    # Refresh to surface the assigned PKs.
    await db.refresh(parent)
    for c in children:
        await db.refresh(c)

    return EventBulkCreateResponse(
        parent_id=parent.id,
        child_ids=[c.id for c in children],
        count=len(children),
    )


@router.get("/{event_id}", response_model=EventWithStats)
@limiter.limit("120/minute")
async def get_event(
    request: Request, event_id: int, db: AsyncSession = Depends(get_db)
) -> EventWithStats:
    result = await db.execute(
        select(Event).where(Event.id == event_id).where(Event.is_published == True)
    )
    event = result.scalar_one_or_none()
    if not event:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Event not found")

    # Get registration count
    count_result = await db.execute(
        select(func.count(EventRegistration.id))
        .where(EventRegistration.event_id == event_id)
        .where(EventRegistration.status == EventRegistrationStatus.CONFIRMED.value)
    )
    reg_count = count_result.scalar() or 0

    spots_remaining = None
    if event.max_attendees:
        spots_remaining = max(0, event.max_attendees - reg_count)

    # Include average rating for past events (only approved, non-removed reviews)
    average_rating = None
    review_count = 0
    now = datetime.now(timezone.utc)
    if _ensure_aware_start(event.start_time) < now:
        rating_result = await db.execute(
            select(func.avg(EventReview.rating), func.count(EventReview.id))
            .where(EventReview.event_id == event_id)
            .where(EventReview.moderation_status == ReviewModerationStatus.APPROVED.value)
            .where(EventReview.is_removed == 0)
        )
        rating_row = rating_result.one()
        average_rating = round(float(rating_row[0]), 1) if rating_row[0] else None
        review_count = rating_row[1] or 0

    branch_names = await _branch_names_by_id(db, {event.branch_id})
    payload = EventResponse.model_validate(event).model_dump()
    payload["branch_name"] = branch_names.get(event.branch_id)

    return EventWithStats(
        **payload,
        registration_count=reg_count,
        spots_remaining=spots_remaining,
        average_rating=average_rating,
        review_count=review_count,
    )


@router.get("/{event_id}/related", response_model=RelatedEventsResponse)
@limiter.limit("60/minute")
async def get_related_events(
    request: Request,
    event_id: int,
    limit: int = Query(3, ge=1, le=10, description="Maximum number of related events"),
    db: AsyncSession = Depends(get_db),
) -> RelatedEventsResponse:
    """
    Get related events based on category and audience.
    Returns up to 'limit' events that share the same category or audience.
    """
    # Get the source event
    result = await db.execute(
        select(Event).where(Event.id == event_id).where(Event.is_published == True)
    )
    event = result.scalar_one_or_none()
    if not event:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Event not found")

    now = datetime.now(timezone.utc)

    # Build query for related events
    # Match by category OR audience, exclude the current event, only upcoming
    conditions = []
    if event.category:
        conditions.append(Event.category == event.category)
    if event.audience:
        conditions.append(Event.audience == event.audience)

    if not conditions:
        # No category or audience to match on
        return RelatedEventsResponse(items=[], source_event_id=event_id)

    query = (
        select(Event)
        .where(Event.is_published == True)
        .where(Event.id != event_id)
        .where(Event.start_time >= now)
        .where(or_(*conditions))
        .order_by(Event.start_time)
        .limit(limit)
    )

    result = await db.execute(query)
    related_events = result.scalars().all()

    # Get registration counts
    event_ids = [e.id for e in related_events]
    reg_counts = {}
    if event_ids:
        count_result = await db.execute(
            select(EventRegistration.event_id, func.count(EventRegistration.id))
            .where(EventRegistration.event_id.in_(event_ids))
            .where(EventRegistration.status == EventRegistrationStatus.CONFIRMED.value)
            .group_by(EventRegistration.event_id)
        )
        reg_counts = dict(count_result.all())

    items: list[EventWithStats] = []
    for e in related_events:
        reg_count = reg_counts.get(e.id, 0)
        spots_remaining = None
        if e.max_attendees:
            spots_remaining = max(0, e.max_attendees - reg_count)

        event_with_stats = EventWithStats(
            **EventResponse.model_validate(e).model_dump(),
            registration_count=reg_count,
            spots_remaining=spots_remaining,
            average_rating=None,  # Related events don't include ratings
            review_count=0,
        )
        items.append(event_with_stats)

    return RelatedEventsResponse(items=items, source_event_id=event_id)


@router.post("", response_model=EventResponse, status_code=status.HTTP_201_CREATED)
async def create_event(
    event_in: EventCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Create a new event. Requires staff or admin role."""
    event = Event(**event_in.model_dump())
    db.add(event)
    try:
        await db.commit()
        await db.refresh(event)
    except Exception:
        await db.rollback()
        logger.exception("Failed to create event")
        raise InternalServerError(code=ErrorCode.DATABASE_ERROR) from None
    return event


@router.put("/{event_id}", response_model=EventResponse)
async def update_event(
    event_id: int,
    event_in: EventUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Update an event. Requires staff or admin role."""
    event = await get_or_404(db, Event, event_id, "Event not found")

    # Check if reducing max_attendees below current confirmed count
    if event_in.max_attendees is not None:
        count_result = await db.execute(
            select(func.count(EventRegistration.id))
            .where(EventRegistration.event_id == event_id)
            .where(EventRegistration.status == EventRegistrationStatus.CONFIRMED.value)
        )
        current_count = count_result.scalar() or 0
        if event_in.max_attendees < current_count:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Cannot reduce capacity below current registration count ({current_count})",
            )

    update_fields = event_in.model_dump(exclude_unset=True)

    # Validate partial time updates against existing event data
    proposed_start_time = update_fields.get("start_time", event.start_time)
    proposed_end_time = update_fields.get("end_time", event.end_time)
    if proposed_end_time is not None and proposed_end_time <= proposed_start_time:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="end_time must be after start_time",
        )

    for field, value in update_fields.items():
        setattr(event, field, value)

    await db.commit()
    await db.refresh(event)
    return event


@router.delete("/{event_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_event(
    event_id: int,
    reason: str | None = Query(
        None,
        description="Optional cancellation reason included in the patron notification.",
    ),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Delete an event. Requires staff or admin role.

    Before deleting, every confirmed/waitlisted registration is marked
    CANCELLED (preserves a clear audit trail rather than relying solely on
    the FK CASCADE) and an EVENT_CANCELLED email is dispatched to each
    affected patron. Email failures never block deletion.
    """
    result = await db.execute(select(Event).where(Event.id == event_id).with_for_update())
    event = result.scalar_one_or_none()
    if not event:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Event not found")

    # Snapshot affected registrations before deletion. We mark them CANCELLED
    # explicitly (instead of relying on ondelete=CASCADE) so the audit trail
    # shows an intentional cancellation rather than a silent row vanish.
    affected_result = await db.execute(
        select(EventRegistration)
        .where(EventRegistration.event_id == event_id)
        .where(
            EventRegistration.status.in_(
                [
                    EventRegistrationStatus.CONFIRMED.value,
                    EventRegistrationStatus.WAITLISTED.value,
                ]
            )
        )
    )
    affected_registrations = affected_result.scalars().all()

    cancellation_reason = reason or "The library has cancelled this event."
    event_title = event.title
    event_date_str = event.start_time.strftime("%B %d, %Y")
    event_time_str = event.start_time.strftime("%I:%M %p")
    event_location_str = event.location or "See event details"

    # Notify affected patrons before tearing down the event row. Each send is
    # individually guarded so a single failure cannot block the deletion.
    for reg in affected_registrations:
        await _send_event_email(
            NType.EVENT_CANCELLED,
            reg.patron_email,
            {
                "patron_name": reg.patron_name,
                "event_title": event_title,
                "event_date": event_date_str,
                "event_time": event_time_str,
                "event_location": event_location_str,
                "cancellation_reason": cancellation_reason,
            },
            db,
        )

    # Mark registrations CANCELLED for audit clarity, then drop the event.
    for reg in affected_registrations:
        reg.status = EventRegistrationStatus.CANCELLED.value

    await db.flush()
    await db.delete(event)
    await db.commit()


@router.post(
    "/{event_id}/register", response_model=RegistrationResponse, status_code=status.HTTP_201_CREATED
)
@limiter.limit("10/minute")
async def register_for_event(  # noqa: role-check -- public event registration, Turnstile-gated
    request: Request,
    event_id: int,
    registration: RegistrationCreate,
    db: AsyncSession = Depends(get_db),
    current_user: Optional[User] = Depends(get_optional_user),
):
    # Bot verification (Cloudflare Turnstile). Fails open in dev when the
    # secret isn't configured; production deployments must set CF_TURNSTILE_SECRET.
    remote_ip = request.client.host if request.client else None
    if not await verify_turnstile(registration.turnstile_token, remote_ip):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Bot verification failed",
        )

    # Check event exists and is published (with row lock to prevent race conditions)
    result = await db.execute(
        select(Event)
        .where(Event.id == event_id)
        .where(Event.is_published == True)
        .with_for_update()
    )
    event = result.scalar_one_or_none()
    if not event:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Event not found")

    # Check if event has already started
    now = datetime.now(timezone.utc)
    if event.start_time <= now:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot register for an event that has already started",
        )

    # Check if event requires registration
    if not event.registration_required:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This event does not require registration",
        )

    # Normalize email for consistent comparison and storage. Email is
    # optional when a phone number is given (schema enforces at-least-one),
    # so phone-only registrations dedupe on phone instead.
    normalized_email = (
        normalize_email(registration.patron_email) if registration.patron_email else None
    )

    # Check for duplicate registration (confirmed or waitlisted)
    active_statuses = [
        EventRegistrationStatus.CONFIRMED.value,
        EventRegistrationStatus.WAITLISTED.value,
    ]
    if normalized_email:
        dup_filter = func.lower(EventRegistration.patron_email) == normalized_email
    else:
        dup_filter = EventRegistration.patron_phone == registration.patron_phone
    existing = await db.execute(
        select(EventRegistration)
        .where(EventRegistration.event_id == event_id)
        .where(dup_filter)
        .where(EventRegistration.status.in_(active_statuses))
    )
    if existing.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="You are already registered for this event",
        )

    # Check capacity (lock already held on event row)
    reg_status = EventRegistrationStatus.CONFIRMED.value
    if event.max_attendees:
        count_result = await db.execute(
            select(func.count(EventRegistration.id))
            .where(EventRegistration.event_id == event_id)
            .where(EventRegistration.status == EventRegistrationStatus.CONFIRMED.value)
        )
        current_count = count_result.scalar() or 0
        if current_count >= event.max_attendees:
            # New waitlist entries use the claim-token flow. Legacy waitlisted
            # registrations still drain through cancel_registration.
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "error": "event_full",
                    "waitlist_url": f"/api/v1/events/{event_id}/waitlist",
                },
            )

    # Photo-release: only persist patron's answer when the event actually
    # asked the question. If event.photos_will_be_taken is False, store NULL
    # regardless of what the client sent so the three-valued semantics hold.
    photo_release = registration.photo_release_granted if event.photos_will_be_taken else None

    new_registration = EventRegistration(
        event_id=event_id,
        patron_name=registration.patron_name,
        patron_email=normalized_email,
        patron_phone=registration.patron_phone,
        user_id=current_user.id if current_user else None,
        status=reg_status,
        reminder_requested=registration.reminder_requested,
        accommodation_requested=registration.accommodation_requested,
        accommodation_details=registration.accommodation_details,
        photo_release_granted=photo_release,
    )
    db.add(new_registration)
    try:
        await db.commit()
    except IntegrityError:
        # Partial unique index (event_id, lower(patron_email)) WHERE status IN
        # ('confirmed','waitlisted') blocks duplicate active registrations.
        # The pre-check above usually catches duplicates, but a concurrent
        # request from a second browser tab can pass both unlocked SELECTs
        # before either commits. Translate to a clean 409.
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="You are already registered for this event",
        ) from None
    await db.refresh(new_registration)

    # Calculate waitlist position if waitlisted
    waitlist_position = None
    if reg_status == EventRegistrationStatus.WAITLISTED.value:
        # Get all waitlisted registrations ordered by registration time
        waitlist_result = await db.execute(
            select(EventRegistration.id)
            .where(EventRegistration.event_id == event_id)
            .where(EventRegistration.status == EventRegistrationStatus.WAITLISTED.value)
            .order_by(EventRegistration.registered_at)
        )
        waitlist_ids = [row[0] for row in waitlist_result.all()]
        try:
            waitlist_position = waitlist_ids.index(new_registration.id) + 1
        except ValueError:
            waitlist_position = len(waitlist_ids)

    # Send event registration confirmation email
    if reg_status != EventRegistrationStatus.WAITLISTED.value:
        await _send_event_email(
            NType.EVENT_REGISTRATION_CONFIRMATION,
            normalized_email,
            {
                "patron_name": registration.patron_name,
                "event_title": event.title,
                "event_date": event.start_time.strftime("%B %d, %Y"),
                "event_time": event.start_time.strftime("%I:%M %p"),
                "event_location": event.location or "See event details",
            },
            db,
        )

    # Build response with waitlist_position
    response_dict = RegistrationResponse.model_validate(new_registration).model_dump()
    response_dict["waitlist_position"] = waitlist_position

    return response_dict


router.include_router(event_waitlist_router)
