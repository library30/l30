# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""BIBFRAME instance and item routes."""

import json
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Header, Query, Request, status
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from ...core.database import get_db
from .dependencies import require_staff
from ...core.rate_limit import limiter
from ...models.bibframe import (
    BibframeInstance,
    BibframeItem,
    BibframeWork,
)
from ...models.user import User
from ...schemas.bibframe import (
    InstanceCreate,
    InstanceResponse,
    ItemCreate,
    ItemResponse,
)
from ...schemas.linked_data import (
    InstanceListItem,
    InstancesListResponse,
    ItemListItem,
    ItemsListResponse,
)
from ...services.bibframe_rdf_service import bibframe_rdf_service
from .linked_data_helpers import create_linked_data_response, get_preferred_format

router = APIRouter()


# ============================================================================
# Instance Endpoints
# ============================================================================


@router.get("/instances", response_model=InstancesListResponse)
@limiter.limit("60/minute")
async def list_instances(
    request: Request,
    q: Optional[str] = Query(None, max_length=500),
    isbn: Optional[str] = Query(None, max_length=17),
    publisher: Optional[str] = Query(None, max_length=255),
    year_from: Optional[int] = Query(None, ge=1),
    year_to: Optional[int] = Query(None, le=9999),
    work_id: Optional[int] = None,
    page: int = Query(1, ge=1),
    per_page: int = Query(20, ge=1, le=100),
    accept: Optional[str] = Header(None),
    db: AsyncSession = Depends(get_db),
):
    """List and search BIBFRAME Instances."""
    query = select(BibframeInstance).options(
        selectinload(BibframeInstance.work),
        selectinload(BibframeInstance.contributors),
    )

    if q:
        safe_q = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        query = query.where(BibframeInstance.title.ilike(f"%{safe_q}%"))
    if isbn:
        safe_isbn = isbn.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        query = query.where(
            or_(
                BibframeInstance.isbn_13.ilike(f"%{safe_isbn}%"),
                BibframeInstance.isbn_10.ilike(f"%{safe_isbn}%"),
            )
        )
    if publisher:
        safe_publisher = publisher.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        query = query.where(BibframeInstance.publisher.ilike(f"%{safe_publisher}%"))
    if year_from:
        query = query.where(BibframeInstance.publication_year >= year_from)
    if year_to:
        query = query.where(BibframeInstance.publication_year <= year_to)
    if work_id:
        query = query.where(BibframeInstance.work_id == work_id)

    count_query = select(func.count()).select_from(query.subquery())
    total = await db.scalar(count_query)

    query = query.offset((page - 1) * per_page).limit(per_page)
    result = await db.execute(query)
    instances = result.scalars().all()

    format = get_preferred_format(accept)

    if format == "jsonld":
        jsonld_instances = [
            bibframe_rdf_service.instance_to_jsonld(i, embed_context=False) for i in instances
        ]
        return create_linked_data_response(
            {
                "@context": bibframe_rdf_service.JSONLD_CONTEXT,
                "@graph": jsonld_instances,
            },
            format,
        )

    return InstancesListResponse(
        items=[
            InstanceListItem(
                id=i.id,
                uri=bibframe_rdf_service.get_instance_uri(i),
                title=i.title,
                isbn_13=i.isbn_13,
                publisher=i.publisher,
                publication_year=i.publication_year,
                work_id=i.work_id,
                work_title=i.work.title if i.work else None,
            )
            for i in instances
        ],
        total=total,
        page=page,
        per_page=per_page,
        pages=(total + per_page - 1) // per_page if total else 0,
    )


@router.get("/instances/{instance_id}")
@limiter.limit("120/minute")
async def get_instance(
    request: Request,
    instance_id: int,
    include_work: bool = Query(True),
    include_items: bool = Query(True),
    accept: Optional[str] = Header(None),
    db: AsyncSession = Depends(get_db),
):
    """Get a single BIBFRAME Instance with content negotiation."""
    query = (
        select(BibframeInstance)
        .where(BibframeInstance.id == instance_id)
        .options(
            selectinload(BibframeInstance.contributors),
            selectinload(BibframeInstance.authority_links),
        )
    )

    if include_work:
        query = query.options(selectinload(BibframeInstance.work))
    if include_items:
        query = query.options(selectinload(BibframeInstance.items))

    result = await db.execute(query)
    instance = result.scalar_one_or_none()

    if not instance:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Instance not found")

    format = get_preferred_format(accept)

    if format == "jsonld":
        jsonld = bibframe_rdf_service.instance_to_jsonld(
            instance,
            include_work=include_work,
            include_items=include_items,
        )
        return create_linked_data_response(jsonld, format)

    elif format == "turtle":
        turtle = bibframe_rdf_service.instance_to_turtle(
            instance,
            include_work=include_work,
            include_items=include_items,
        )
        return create_linked_data_response(turtle, format)

    return {
        "id": instance.id,
        "uri": bibframe_rdf_service.get_instance_uri(instance),
        "work_id": instance.work_id,
        "title": instance.title,
        "subtitle": instance.subtitle,
        "instance_type": str(instance.instance_type) if instance.instance_type else None,
        "carrier_type": str(instance.carrier_type) if instance.carrier_type else None,
        "media_type": str(instance.media_type) if instance.media_type else None,
        "isbn_10": instance.isbn_10,
        "isbn_13": instance.isbn_13,
        "lccn": instance.lccn,
        "oclc_number": instance.oclc_number,
        "publisher": instance.publisher,
        "publisher_place": instance.publisher_place,
        "publication_year": instance.publication_year,
        "edition": instance.edition,
        "extent": instance.extent,
        "page_count": instance.page_count,
        "cover_url": instance.cover_url,
        "work": {
            "id": instance.work.id,
            "title": instance.work.title,
        }
        if instance.work
        else None,
        "items": [
            {"id": it.id, "barcode": it.barcode, "status": it.circulation_status}
            for it in (instance.items or [])
        ]
        if include_items
        else None,
        "created_at": instance.created_at.isoformat() if instance.created_at else None,
    }


@router.post("/instances", response_model=InstanceResponse, status_code=status.HTTP_201_CREATED)
@limiter.limit("30/minute")
async def create_instance(
    request: Request,
    instance_data: InstanceCreate,
    current_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """Create a new BIBFRAME Instance."""
    # Verify work exists
    work_result = await db.execute(
        select(BibframeWork).where(BibframeWork.id == instance_data.work_id)
    )
    if not work_result.scalar_one_or_none():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Work not found")

    instance = BibframeInstance(
        work_id=instance_data.work_id,
        uri=instance_data.uri,
        title=instance_data.title,
        subtitle=instance_data.subtitle,
        title_statement=instance_data.title_statement,
        instance_type=instance_data.instance_type,
        carrier_type=instance_data.carrier_type,
        media_type=instance_data.media_type,
        isbn_10=instance_data.isbn_10,
        isbn_13=instance_data.isbn_13,
        issn=instance_data.issn,
        lccn=instance_data.lccn,
        oclc_number=instance_data.oclc_number,
        publisher=instance_data.publisher,
        publisher_place=instance_data.publisher_place,
        publication_date=instance_data.publication_date,
        publication_year=instance_data.publication_year,
        copyright_date=instance_data.copyright_date,
        edition=instance_data.edition,
        edition_number=instance_data.edition_number,
        extent=instance_data.extent,
        dimensions=instance_data.dimensions,
        page_count=instance_data.page_count,
        digital_format=instance_data.digital_format,
        file_size=instance_data.file_size,
        access_url=instance_data.access_url,
        cover_url=instance_data.cover_url,
        thumbnail_url=instance_data.thumbnail_url,
        notes=json.dumps(instance_data.notes) if instance_data.notes else None,
        source=instance_data.source,
        source_record_id=instance_data.source_record_id,
        marc_record=instance_data.marc_record,
        catalog_item_id=instance_data.catalog_item_id,
        linked_data=instance_data.linked_data,
    )

    db.add(instance)
    await db.commit()
    await db.refresh(instance)

    return InstanceResponse.model_validate(instance)


# ============================================================================
# Item Endpoints
# ============================================================================


@router.get("/items", response_model=ItemsListResponse)
@limiter.limit("60/minute")
async def list_items(
    request: Request,
    barcode: Optional[str] = Query(None, max_length=50),
    call_number: Optional[str] = Query(None, max_length=100),
    branch: Optional[str] = Query(None, max_length=100),
    status: Optional[str] = Query(None, max_length=50),
    instance_id: Optional[int] = None,
    page: int = Query(1, ge=1),
    per_page: int = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
):
    """List and search BIBFRAME Items."""
    query = select(BibframeItem).options(selectinload(BibframeItem.instance))

    if barcode:
        query = query.where(BibframeItem.barcode == barcode)
    if call_number:
        safe_call = call_number.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        query = query.where(BibframeItem.call_number.ilike(f"%{safe_call}%"))
    if branch:
        query = query.where(BibframeItem.library_branch == branch)
    if status:
        query = query.where(BibframeItem.circulation_status == status)
    if instance_id:
        query = query.where(BibframeItem.instance_id == instance_id)

    count_query = select(func.count()).select_from(query.subquery())
    total = await db.scalar(count_query)

    query = query.offset((page - 1) * per_page).limit(per_page)
    result = await db.execute(query)
    items = result.scalars().all()

    return ItemsListResponse(
        items=[
            ItemListItem(
                id=it.id,
                uri=bibframe_rdf_service.get_item_uri(it),
                barcode=it.barcode,
                call_number=it.call_number,
                branch=it.library_branch,
                location=it.shelving_location,
                status=it.circulation_status,
                instance_id=it.instance_id,
                instance_title=it.instance.title if it.instance else None,
            )
            for it in items
        ],
        total=total,
        page=page,
        per_page=per_page,
        pages=(total + per_page - 1) // per_page if total else 0,
    )


@router.get("/items/{item_id}")
@limiter.limit("120/minute")
async def get_item(
    request: Request,
    item_id: int,
    accept: Optional[str] = Header(None),
    db: AsyncSession = Depends(get_db),
):
    """Get a single BIBFRAME Item with content negotiation."""
    query = (
        select(BibframeItem)
        .where(BibframeItem.id == item_id)
        .options(
            selectinload(BibframeItem.instance),
            selectinload(BibframeItem.authority_links),
        )
    )

    result = await db.execute(query)
    item = result.scalar_one_or_none()

    if not item:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Item not found")

    format = get_preferred_format(accept)

    if format == "jsonld":
        jsonld = bibframe_rdf_service.item_to_jsonld(item)
        return create_linked_data_response(jsonld, format)

    elif format == "turtle":
        turtle = bibframe_rdf_service.item_to_turtle(item)
        return create_linked_data_response(turtle, format)

    return {
        "id": item.id,
        "uri": bibframe_rdf_service.get_item_uri(item),
        "instance_id": item.instance_id,
        "barcode": item.barcode,
        "call_number": item.call_number,
        "copy_number": item.copy_number,
        "shelving_location": item.shelving_location,
        "library_branch": item.library_branch,
        "collection": item.collection,
        "circulation_status": item.circulation_status,
        "is_holdable": item.is_holdable,
        "is_loanable": item.is_loanable,
        "condition": item.condition,
        "public_note": item.public_note,
        "instance": {
            "id": item.instance.id,
            "title": item.instance.title,
        }
        if item.instance
        else None,
        "created_at": item.created_at.isoformat() if item.created_at else None,
    }


@router.post("/items", response_model=ItemResponse, status_code=status.HTTP_201_CREATED)
@limiter.limit("30/minute")
async def create_item(
    request: Request,
    item_data: ItemCreate,
    current_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """Create a new BIBFRAME Item."""
    # Verify instance exists
    inst_result = await db.execute(
        select(BibframeInstance).where(BibframeInstance.id == item_data.instance_id)
    )
    if not inst_result.scalar_one_or_none():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Instance not found")

    item = BibframeItem(
        instance_id=item_data.instance_id,
        uri=item_data.uri,
        barcode=item_data.barcode,
        accession_number=item_data.accession_number,
        copy_number=item_data.copy_number,
        call_number=item_data.call_number,
        shelving_location=item_data.shelving_location,
        sublocation=item_data.sublocation,
        library_branch=item_data.library_branch,
        collection=item_data.collection,
        circulation_status=item_data.circulation_status,
        is_holdable=item_data.is_holdable,
        is_loanable=item_data.is_loanable,
        condition=item_data.condition,
        condition_notes=item_data.condition_notes,
        acquisition_date=item_data.acquisition_date,
        acquisition_source=item_data.acquisition_source,
        acquisition_price=item_data.acquisition_price,
        fund_code=item_data.fund_code,
        electronic_locator=item_data.electronic_locator,
        access_restrictions=item_data.access_restrictions,
        public_note=item_data.public_note,
        staff_note=item_data.staff_note,
        item_copy_id=item_data.item_copy_id,
        linked_data=item_data.linked_data,
    )

    db.add(item)
    await db.commit()
    await db.refresh(item)

    return ItemResponse.model_validate(item)
