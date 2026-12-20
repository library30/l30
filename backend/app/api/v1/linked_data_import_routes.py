# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""MARC-to-BIBFRAME conversion and Library of Congress import routes."""

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from ...core.database import get_db
from ...core.shortcuts import get_or_404
from .dependencies import require_staff
from ...core.rate_limit import limiter
from ...models.catalog import CatalogItem
from ...models.user import User
from ...schemas.bibframe import (
    InstanceResponse,
    LocImportRequest,
    LocSearchRequest,
    LocSearchResponse,
    MarcToBibframeRequest,
    MarcToBibframeResponse,
    WorkResponse,
)
from ...schemas.linked_data import (
    LocImportInstanceInfo,
    LocImportResponse,
    LocImportWorkInfo,
)
from ...services.loc_bibframe_service import loc_bibframe_service
from ...services.marc_to_bibframe_service import marc_to_bibframe_service

router = APIRouter()


# ============================================================================
# Conversion and Import Endpoints
# ============================================================================


@router.post("/convert/marc-to-bibframe", response_model=MarcToBibframeResponse)
@limiter.limit("10/minute")
async def convert_marc_to_bibframe(
    request: Request,
    data: MarcToBibframeRequest,
    current_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """
    Convert a MARC record to BIBFRAME entities.

    Accepts MARC in XML or JSON format and creates Work, Instance,
    Contributor, and Subject records.
    """
    result = None

    if data.marc_xml:
        result = marc_to_bibframe_service.convert_marc_xml(data.marc_xml)
    elif data.marc_json:
        # For JSON, we need to convert to pymarc Record first
        # This is a simplified approach
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="MARC JSON not yet supported. Use MARC XML.",
        )
    elif data.catalog_item_id:
        # Convert from existing catalog item
        catalog_item = await get_or_404(
            db, CatalogItem, data.catalog_item_id, "Catalog item not found"
        )
        result = marc_to_bibframe_service.convert_catalog_item(catalog_item)
    else:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Provide marc_xml or catalog_item_id"
        )

    if not result or not result.get("work"):
        return MarcToBibframeResponse(
            warnings=result.get("warnings", []) if result else ["Conversion failed"]
        )

    # Save entities if requested
    if data.create_entities:
        work = result["work"]
        instance = result["instance"]

        db.add(work)
        await db.flush()

        if instance:
            instance.work_id = work.id
            db.add(instance)
            await db.flush()

        # Save contributors
        for contrib in result.get("contributors", []):
            db.add(contrib)
            await db.flush()

        # Save subjects
        for subj in result.get("subjects", []):
            db.add(subj)
            await db.flush()

        await db.commit()

        # Refresh to get IDs
        await db.refresh(work)
        if instance:
            await db.refresh(instance)

    return MarcToBibframeResponse(
        work=WorkResponse.model_validate(result["work"]) if result.get("work") else None,
        instance=InstanceResponse.model_validate(result["instance"])
        if result.get("instance")
        else None,
        warnings=result.get("warnings", []),
    )


@router.post("/import/loc/search", response_model=LocSearchResponse)
@limiter.limit("10/minute")
async def search_loc_bibframe(
    request: Request,
    data: LocSearchRequest,
    current_user: User = Depends(require_staff),
):
    """
    Search Library of Congress BIBFRAME data.

    Returns a list of matching records that can be imported.
    """
    result = await loc_bibframe_service.search(
        query=data.query,
        search_type=data.search_type,
        max_results=data.max_results,
    )

    return LocSearchResponse(
        results=[
            {
                "uri": r["uri"],
                "title": r["title"],
                "contributors": r["contributors"],
                "publication_info": r.get("publication_info"),
                "identifiers": r.get("identifiers", {}),
                "work_type": r.get("work_type"),
            }
            for r in result.get("results", [])
        ],
        total_results=result.get("total_results", 0),
        query=data.query,
    )


@router.post("/import/loc", response_model=LocImportResponse)
@limiter.limit("5/minute")
async def import_from_loc(
    request: Request,
    data: LocImportRequest,
    current_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """
    Import a BIBFRAME record from Library of Congress.

    Fetches the record from id.loc.gov and creates local
    Work, Instance, Contributor, and Subject records.
    """
    result = await loc_bibframe_service.import_work(
        uri=data.uri,
        create_instances=data.create_instance,
        link_authorities=data.link_authorities,
    )

    if not result.get("work"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=result.get("warnings", ["Import failed"])[0],
        )

    # Save to database
    work = result["work"]
    if data.catalog_item_id:
        work.catalog_item_id = data.catalog_item_id

    db.add(work)
    await db.flush()

    # Save instances
    saved_instances = []
    for instance in result.get("instances", []):
        instance.work_id = work.id
        db.add(instance)
        await db.flush()
        saved_instances.append(instance)

    # Save contributors
    for contrib in result.get("contributors", []):
        db.add(contrib)
        await db.flush()

    # Save subjects
    for subj in result.get("subjects", []):
        db.add(subj)
        await db.flush()

    # Save authority links
    for link in result.get("authority_links", []):
        link.work_id = work.id
        db.add(link)

    await db.commit()
    await db.refresh(work)

    return LocImportResponse(
        work=LocImportWorkInfo(
            id=work.id,
            uri=work.uri,
            title=work.title,
        ),
        instances=[
            LocImportInstanceInfo(id=i.id, title=i.title, isbn=i.isbn_13) for i in saved_instances
        ],
        contributors_count=len(result.get("contributors", [])),
        subjects_count=len(result.get("subjects", [])),
        warnings=result.get("warnings", []),
    )
