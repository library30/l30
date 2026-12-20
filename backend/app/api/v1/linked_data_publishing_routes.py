# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Schema.org, SEO, and bulk RDF export routes."""

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from ...core.database import get_db
from ...core.shortcuts import get_or_404
from .dependencies import require_staff
from ...core.rate_limit import limiter
from ...models.bibframe import (
    BibframeInstance,
    BibframeItem,
    BibframeWork,
)
from ...models.catalog import CatalogItem
from ...models.user import User
from ...schemas.bibframe import (
    BibframeExportRequest,
)
from ...services.bibframe_rdf_service import bibframe_rdf_service
from ...services.schema_org_service import schema_org_service

router = APIRouter()


# ============================================================================
# Schema.org and SEO Endpoints
# ============================================================================


@router.get("/schema-org/work/{work_id}")
@limiter.limit("120/minute")
async def get_work_schema_org(
    request: Request,
    work_id: int,
    db: AsyncSession = Depends(get_db),
):
    """
    Get Schema.org JSON-LD for a Work.

    This markup can be embedded in HTML pages for SEO.
    """
    result = await db.execute(
        select(BibframeWork)
        .where(BibframeWork.id == work_id)
        .options(
            selectinload(BibframeWork.contributors),
            selectinload(BibframeWork.subjects),
            selectinload(BibframeWork.instances),
            selectinload(BibframeWork.authority_links),
        )
    )
    work = result.scalar_one_or_none()

    if not work:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Work not found")

    schema = schema_org_service.work_to_schema_org(
        work,
        instances=work.instances,
        contributors=work.contributors,
        subjects=work.subjects,
    )

    return JSONResponse(
        content=schema,
        media_type="application/ld+json",
    )


@router.get("/schema-org/instance/{instance_id}")
@limiter.limit("120/minute")
async def get_instance_schema_org(
    request: Request,
    instance_id: int,
    db: AsyncSession = Depends(get_db),
):
    """Get Schema.org JSON-LD for an Instance."""
    result = await db.execute(
        select(BibframeInstance)
        .where(BibframeInstance.id == instance_id)
        .options(
            # instance_to_schema_org reads work.contributors -- load the nested
            # hop, not just the work, or the sync call lazy-loads it and raises
            # MissingGreenlet.
            selectinload(BibframeInstance.work).selectinload(BibframeWork.contributors),
            selectinload(BibframeInstance.items),
        )
    )
    instance = result.scalar_one_or_none()

    if not instance:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Instance not found")

    schema = schema_org_service.instance_to_schema_org(
        instance,
        work=instance.work,
        items=instance.items,
    )

    return JSONResponse(
        content=schema,
        media_type="application/ld+json",
    )


@router.get("/schema-org/catalog/{catalog_item_id}")
@limiter.limit("120/minute")
async def get_catalog_item_schema_org(
    request: Request,
    catalog_item_id: int,
    db: AsyncSession = Depends(get_db),
):
    """
    Get Schema.org JSON-LD for an existing CatalogItem.

    Provides backward compatibility for the existing catalog system.
    """
    item = await get_or_404(db, CatalogItem, catalog_item_id, "Catalog item not found")

    schema = schema_org_service.catalog_item_to_schema_org(item)

    return JSONResponse(
        content=schema,
        media_type="application/ld+json",
    )


@router.get("/schema-org/library")
@limiter.limit("60/minute")
async def get_library_schema_org(request: Request):
    """Get Schema.org JSON-LD for the library organization."""
    schema = schema_org_service.generate_library_organization_schema()
    return JSONResponse(
        content=schema,
        media_type="application/ld+json",
    )


# ============================================================================
# Bulk Export Endpoints
# ============================================================================


@router.post("/export/rdf")
@limiter.limit("5/minute")
async def export_rdf(
    request: Request,
    data: BibframeExportRequest,
    current_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """
    Export BIBFRAME data in RDF format.

    Supports JSON-LD and Turtle output formats.
    """
    works = []
    instances = []
    items = []

    if data.work_ids:
        result = await db.execute(
            select(BibframeWork)
            .where(BibframeWork.id.in_(data.work_ids))
            .options(
                selectinload(BibframeWork.contributors),
                selectinload(BibframeWork.subjects),
                selectinload(BibframeWork.authority_links),
            )
        )
        works = result.scalars().all()

    if data.instance_ids:
        result = await db.execute(
            select(BibframeInstance)
            .where(BibframeInstance.id.in_(data.instance_ids))
            .options(selectinload(BibframeInstance.authority_links))
        )
        instances = result.scalars().all()

    if data.item_ids:
        result = await db.execute(select(BibframeItem).where(BibframeItem.id.in_(data.item_ids)))
        items = result.scalars().all()

    output = bibframe_rdf_service.export_graph(
        works=list(works),
        instances=list(instances),
        items=list(items),
        format=data.format,
        include_authorities=data.include_authorities,
    )

    media_type = "application/ld+json" if data.format == "jsonld" else "text/turtle"

    return Response(
        content=output,
        media_type=media_type,
        headers={
            "Content-Disposition": f"attachment; filename=bibframe_export.{data.format}",
        },
    )
