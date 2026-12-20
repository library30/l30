# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""
Linked Data API Endpoints for BIBFRAME and RDF

This module provides REST API endpoints for:
- BIBFRAME Work, Instance, Item CRUD operations
- RDF serialization (JSON-LD, Turtle)
- Content negotiation for linked data clients
- MARC to BIBFRAME conversion
- Library of Congress BIBFRAME import
- Schema.org markup generation
- Authority linking (VIAF, LCNAF, Wikidata)

Content Negotiation:
- Accept: application/ld+json → JSON-LD
- Accept: text/turtle → Turtle
- Accept: application/json → Standard JSON API response

URIs follow linked data principles:
- /works/{id} → BIBFRAME Work
- /instances/{id} → BIBFRAME Instance
- /items/{id} → BIBFRAME Item
- /contributors/{id} → Contributor/Agent
- /subjects/{id} → Subject heading
"""

import json
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Header, Query, Request, Response, status
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from ...core.database import get_db
from ...core.shortcuts import get_or_404
from .dependencies import require_staff
from ...core.rate_limit import limiter
from ...models.bibframe import (
    AuthorityLink,
    BibframeContributor,
    BibframeInstance,
    BibframeItem,
    BibframeSubject,
    BibframeWork,
    work_contributors,
    work_subjects,
)
from ...models.user import User
from ...schemas.bibframe import (
    WorkCreate,
    WorkResponse,
    WorkUpdate,
)
from ...schemas.linked_data import (
    WorkListContributor,
    WorkListItem,
    WorkListSubject,
    WorksListResponse,
)
from ...services.bibframe_rdf_service import bibframe_rdf_service
from .linked_data_helpers import create_linked_data_response, get_preferred_format
from .linked_data_instance_routes import router as instance_router
from .linked_data_contributor_routes import router as contributor_router
from .linked_data_import_routes import router as import_router
from .linked_data_publishing_routes import router as publishing_router
from .linked_data_authority_routes import router as authority_router

router = APIRouter(prefix="/linked-data", tags=["Linked Data"])


# ============================================================================
# Work Endpoints
# ============================================================================


@router.get("/stats")
@limiter.limit("60/minute")
async def get_linked_data_stats(
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Entity counts for the staff Linked Data dashboard."""

    async def _count(model) -> int:
        return await db.scalar(select(func.count()).select_from(model)) or 0

    return {
        "total_works": await _count(BibframeWork),
        "total_instances": await _count(BibframeInstance),
        "total_items": await _count(BibframeItem),
        "total_contributors": await _count(BibframeContributor),
        "total_subjects": await _count(BibframeSubject),
        "authority_links": await _count(AuthorityLink),
    }


@router.get("/works", response_model=WorksListResponse)
@limiter.limit("60/minute")
async def list_works(
    request: Request,
    q: Optional[str] = Query(None, max_length=500),
    title: Optional[str] = Query(None, max_length=500),
    contributor: Optional[str] = Query(None, max_length=255),
    subject: Optional[str] = Query(None, max_length=255),
    language: Optional[str] = Query(None, max_length=10),
    page: int = Query(1, ge=1),
    per_page: int = Query(20, ge=1, le=100),
    include: Optional[str] = Query("full", pattern="^(minimal|full)$"),
    accept: Optional[str] = Header(None),
    db: AsyncSession = Depends(get_db),
):
    """
    List and search BIBFRAME Works.

    Supports content negotiation:
    - Accept: application/ld+json → JSON-LD graph
    - Accept: application/json → Standard paginated response

    Query parameters:
    - include: 'minimal' skips relationship loading for faster list views,
               'full' includes all relationships (default)

    Performance optimization: Uses selectinload to prevent N+1 queries when
    include='full'. For 100 works, prevents ~200 additional queries.
    """
    # Build query with conditional relationship loading
    # Minimal mode: skip contributors/subjects to reduce query count
    if include == "minimal":
        query = select(BibframeWork)
    else:
        # Full mode: eager load all relationships in single query
        query = select(BibframeWork).options(
            selectinload(BibframeWork.contributors),
            selectinload(BibframeWork.subjects),
        )

    # Apply filters
    if q:
        safe_q = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        query = query.where(
            or_(
                BibframeWork.title.ilike(f"%{safe_q}%"),
                BibframeWork.summary.ilike(f"%{safe_q}%"),
            )
        )
    if title:
        safe_title = title.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        query = query.where(BibframeWork.title.ilike(f"%{safe_title}%"))
    if language:
        query = query.where(BibframeWork.language == language)

    # Count total
    count_query = select(func.count()).select_from(query.subquery())
    total = await db.scalar(count_query)

    # Paginate
    query = query.offset((page - 1) * per_page).limit(per_page)
    result = await db.execute(query)
    works = result.scalars().all()

    format = get_preferred_format(accept)

    if format == "jsonld":
        # Return JSON-LD graph
        jsonld_works = [bibframe_rdf_service.work_to_jsonld(w, embed_context=False) for w in works]
        return create_linked_data_response(
            {
                "@context": bibframe_rdf_service.JSONLD_CONTEXT,
                "@graph": jsonld_works,
            },
            format,
        )

    # Standard JSON response
    return WorksListResponse(
        items=[
            WorkListItem(
                id=w.id,
                uri=bibframe_rdf_service.get_work_uri(w),
                title=w.title,
                subtitle=w.subtitle,
                work_type=str(w.work_type) if w.work_type else None,
                language=w.language,
                contributors=[WorkListContributor(id=c.id, name=c.name) for c in w.contributors],
                subjects=[WorkListSubject(id=s.id, label=s.label) for s in w.subjects],
                created_at=None,
            )
            for w in works
        ],
        total=total,
        page=page,
        per_page=per_page,
        pages=(total + per_page - 1) // per_page if total else 0,
    )


@router.get("/works/{work_id}")
@limiter.limit("120/minute")
async def get_work(
    request: Request,
    work_id: int,
    include_instances: bool = Query(True),
    include_authorities: bool = Query(True),
    accept: Optional[str] = Header(None),
    db: AsyncSession = Depends(get_db),
):
    """
    Get a single BIBFRAME Work with content negotiation.

    Supports:
    - Accept: application/ld+json → Full JSON-LD representation
    - Accept: text/turtle → Turtle RDF
    - Accept: application/json → Standard JSON

    Performance optimization: Uses selectinload to prevent N+1 queries.
    Loads all related data in single statement:
    - Contributors and their authority links
    - Subjects and their authority links
    - Authority links for the work itself
    - Instances with their own contributors (if requested)
    """
    query = (
        select(BibframeWork)
        .where(BibframeWork.id == work_id)
        .options(
            # Load contributors and their relationships
            selectinload(BibframeWork.contributors).selectinload(
                BibframeContributor.authority_links
            ),
            # Load subjects and their relationships
            selectinload(BibframeWork.subjects),
            # Load work authority links
            selectinload(BibframeWork.authority_links),
        )
    )

    if include_instances:
        # Load instances with their contributors
        query = query.options(
            selectinload(BibframeWork.instances).selectinload(BibframeInstance.contributors)
        )

    result = await db.execute(query)
    work = result.scalar_one_or_none()

    if not work:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Work not found")

    format = get_preferred_format(accept)

    if format == "jsonld":
        jsonld = bibframe_rdf_service.work_to_jsonld(
            work,
            include_instances=include_instances,
            include_authorities=include_authorities,
        )
        return create_linked_data_response(jsonld, format)

    elif format == "turtle":
        turtle = bibframe_rdf_service.work_to_turtle(
            work,
            include_instances=include_instances,
            include_authorities=include_authorities,
        )
        return create_linked_data_response(turtle, format)

    # Standard JSON
    return {
        "id": work.id,
        "uri": bibframe_rdf_service.get_work_uri(work),
        "title": work.title,
        "subtitle": work.subtitle,
        "title_sort": work.title_sort,
        "work_type": str(work.work_type) if work.work_type else None,
        "language": work.language,
        "original_language": work.original_language,
        "summary": work.summary,
        "table_of_contents": work.table_of_contents,
        "genre_form": json.loads(work.genre_form) if work.genre_form else None,
        "intended_audience": work.intended_audience,
        "dewey_classification": work.dewey_classification,
        "lc_classification": work.lc_classification,
        "series_title": work.series_title,
        "series_number": work.series_number,
        "contributors": [
            {"id": c.id, "name": c.name, "type": c.contributor_type, "viaf_id": c.viaf_id}
            for c in work.contributors
        ],
        "subjects": [
            {"id": s.id, "label": s.label, "type": s.subject_type, "lcsh_id": s.lcsh_id}
            for s in work.subjects
        ],
        "instances": [
            {"id": i.id, "title": i.title, "isbn": i.isbn_13, "publisher": i.publisher}
            for i in (work.instances or [])
        ]
        if include_instances
        else None,
        "authority_links": [
            {"source": l.source, "authority_id": l.authority_id, "uri": l.authority_uri}
            for l in work.authority_links
        ]
        if include_authorities
        else None,
        "source": work.source,
        "created_at": None,
        "updated_at": None,
    }


@router.post("/works", response_model=WorkResponse, status_code=status.HTTP_201_CREATED)
@limiter.limit("30/minute")
async def create_work(
    request: Request,
    work_data: WorkCreate,
    current_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """Create a new BIBFRAME Work."""
    work = BibframeWork(
        uri=work_data.uri,
        title=work_data.title,
        title_sort=work_data.title_sort or work_data.title.lower(),
        subtitle=work_data.subtitle,
        title_variant=json.dumps(work_data.title_variant) if work_data.title_variant else None,
        work_type=work_data.work_type,
        language=work_data.language,
        original_language=work_data.original_language,
        summary=work_data.summary,
        table_of_contents=work_data.table_of_contents,
        genre_form=json.dumps(work_data.genre_form) if work_data.genre_form else None,
        intended_audience=work_data.intended_audience,
        dewey_classification=work_data.dewey_classification,
        lc_classification=work_data.lc_classification,
        series_title=work_data.series_title,
        series_number=work_data.series_number,
        origin_date=work_data.origin_date,
        origin_place=work_data.origin_place,
        notes=json.dumps(work_data.notes) if work_data.notes else None,
        source=work_data.source,
        source_record_id=work_data.source_record_id,
        catalog_item_id=work_data.catalog_item_id,
        linked_data=work_data.linked_data,
    )

    db.add(work)
    await db.commit()
    await db.refresh(work)

    # Link contributors if provided
    if work_data.contributor_ids:
        for contrib_id in work_data.contributor_ids:
            await db.execute(
                work_contributors.insert().values(work_id=work.id, contributor_id=contrib_id)
            )
        await db.commit()

    # Link subjects if provided
    if work_data.subject_ids:
        for subj_id in work_data.subject_ids:
            await db.execute(work_subjects.insert().values(work_id=work.id, subject_id=subj_id))
        await db.commit()

    return WorkResponse.model_validate(work)


@router.patch("/works/{work_id}", response_model=WorkResponse)
@limiter.limit("30/minute")
async def update_work(
    request: Request,
    work_id: int,
    work_data: WorkUpdate,
    current_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """Update a BIBFRAME Work."""
    work = await get_or_404(db, BibframeWork, work_id, "Work not found")

    update_data = work_data.model_dump(exclude_unset=True)

    # Handle JSON fields
    if "title_variant" in update_data and update_data["title_variant"] is not None:
        update_data["title_variant"] = json.dumps(update_data["title_variant"])
    if "genre_form" in update_data and update_data["genre_form"] is not None:
        update_data["genre_form"] = json.dumps(update_data["genre_form"])
    if "notes" in update_data and update_data["notes"] is not None:
        update_data["notes"] = json.dumps(update_data["notes"])

    for field, value in update_data.items():
        setattr(work, field, value)

    await db.commit()
    await db.refresh(work)

    return WorkResponse.model_validate(work)


@router.delete("/works/{work_id}", status_code=status.HTTP_204_NO_CONTENT)
@limiter.limit("10/minute")
async def delete_work(
    request: Request,
    work_id: int,
    current_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """Delete a BIBFRAME Work and all related data."""
    work = await get_or_404(db, BibframeWork, work_id, "Work not found")

    await db.delete(work)
    await db.commit()

    return Response(status_code=status.HTTP_204_NO_CONTENT)


# Included after the work routes so every path registers in the same order as before.
router.include_router(instance_router)
router.include_router(contributor_router)
router.include_router(import_router)
router.include_router(publishing_router)
router.include_router(authority_router)
