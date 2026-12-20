# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""BIBFRAME contributor and subject routes."""

import json
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Header, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from ...core.database import get_db
from ...core.shortcuts import get_or_404
from .dependencies import require_staff
from ...core.rate_limit import limiter
from ...models.bibframe import (
    BibframeContributor,
    BibframeSubject,
)
from ...models.user import User
from ...schemas.bibframe import (
    ContributorCreate,
    ContributorResponse,
    SubjectCreate,
    SubjectResponse,
)
from ...services.bibframe_rdf_service import bibframe_rdf_service
from .linked_data_helpers import create_linked_data_response, get_preferred_format

router = APIRouter()


# ============================================================================
# Contributors and Subjects
# ============================================================================


@router.get("/contributors/{contributor_id}")
@limiter.limit("120/minute")
async def get_contributor(
    request: Request,
    contributor_id: int,
    accept: Optional[str] = Header(None),
    db: AsyncSession = Depends(get_db),
):
    """Get a Contributor with content negotiation."""
    result = await db.execute(
        select(BibframeContributor)
        .where(BibframeContributor.id == contributor_id)
        .options(selectinload(BibframeContributor.authority_links))
    )
    contributor = result.scalar_one_or_none()

    if not contributor:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Contributor not found")

    format = get_preferred_format(accept)

    if format == "jsonld":
        jsonld = bibframe_rdf_service.contributor_to_jsonld(contributor)
        return create_linked_data_response(jsonld, format)

    return {
        "id": contributor.id,
        "uri": bibframe_rdf_service.get_contributor_uri(contributor),
        "name": contributor.name,
        "contributor_type": contributor.contributor_type,
        "given_name": contributor.given_name,
        "family_name": contributor.family_name,
        "birth_date": contributor.birth_date,
        "death_date": contributor.death_date,
        "viaf_id": contributor.viaf_id,
        "lcnaf_id": contributor.lcnaf_id,
        "wikidata_id": contributor.wikidata_id,
        "orcid": contributor.orcid,
    }


@router.post(
    "/contributors", response_model=ContributorResponse, status_code=status.HTTP_201_CREATED
)
@limiter.limit("30/minute")
async def create_contributor(
    request: Request,
    data: ContributorCreate,
    current_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """Create a new Contributor."""
    contributor = BibframeContributor(
        uri=data.uri,
        name=data.name,
        contributor_type=data.contributor_type,
        name_inverted=data.name_inverted,
        name_sort=data.name.lower(),
        given_name=data.given_name,
        family_name=data.family_name,
        birth_date=data.birth_date,
        death_date=data.death_date,
        organization_type=data.organization_type,
        place=data.place,
        alternate_names=json.dumps(data.alternate_names) if data.alternate_names else None,
        biography=data.biography,
        viaf_id=data.viaf_id,
        lcnaf_id=data.lcnaf_id,
        isni=data.isni,
        orcid=data.orcid,
        wikidata_id=data.wikidata_id,
        linked_data=data.linked_data,
    )

    db.add(contributor)
    await db.commit()
    await db.refresh(contributor)

    return ContributorResponse.model_validate(contributor)


@router.get("/subjects/{subject_id}")
@limiter.limit("120/minute")
async def get_subject(
    request: Request,
    subject_id: int,
    accept: Optional[str] = Header(None),
    db: AsyncSession = Depends(get_db),
):
    """Get a Subject with content negotiation."""
    subject = await get_or_404(db, BibframeSubject, subject_id, "Subject not found")

    return {
        "id": subject.id,
        "uri": bibframe_rdf_service.get_subject_uri(subject),
        "label": subject.label,
        "subject_type": subject.subject_type,
        "lcsh_id": subject.lcsh_id,
        "fast_id": subject.fast_id,
        "wikidata_id": subject.wikidata_id,
    }


@router.post("/subjects", response_model=SubjectResponse, status_code=status.HTTP_201_CREATED)
@limiter.limit("30/minute")
async def create_subject(
    request: Request,
    data: SubjectCreate,
    current_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """Create a new Subject."""
    subject = BibframeSubject(
        uri=data.uri,
        label=data.label,
        label_normalized=data.label.lower(),
        subject_type=data.subject_type,
        broader_term=data.broader_term,
        narrower_terms=json.dumps(data.narrower_terms) if data.narrower_terms else None,
        related_terms=json.dumps(data.related_terms) if data.related_terms else None,
        source=data.source,
        source_id=data.source_id,
        lcsh_id=data.lcsh_id,
        fast_id=data.fast_id,
        wikidata_id=data.wikidata_id,
        scope_note=data.scope_note,
        linked_data=data.linked_data,
    )

    db.add(subject)
    await db.commit()
    await db.refresh(subject)

    return SubjectResponse.model_validate(subject)
