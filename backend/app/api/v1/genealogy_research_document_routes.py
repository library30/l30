# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Genealogy research routes: documents and timeline."""

from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from ...core.database import get_db
from ...models.genealogy_research import (
    GenealogyDocument,
    ProjectRole,
    TimelineEvent,
)
from ...models.user import User
from ...schemas.genealogy_research import (
    DocumentCreate,
    DocumentResponse,
    DocumentSummary,
    DocumentUpdate,
    PersonDocumentLinkCreate,
    PersonDocumentLinkResponse,
    TimelineEventCreate,
    TimelineEventResponse,
    TimelineEventUpdate,
    PersonTimelineResponse,
    FamilyTimelineResponse,
)
from ...services.genealogy_research_service import GenealogyResearchService
from .auth import get_current_user
from .genealogy_research_helpers import _check_access

router = APIRouter()


# ============================================================================
# DOCUMENTS
# ============================================================================


@router.post(
    "/projects/{project_id}/documents",
    response_model=DocumentResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_document(
    project_id: int,
    doc_data: DocumentCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Upload/create a document record."""
    await _check_access(db, project_id, current_user.id, ProjectRole.EDITOR)

    return await GenealogyResearchService.create_document(
        db,
        project_id=project_id,
        uploaded_by=current_user.id,
        **doc_data.model_dump(),
    )


@router.get(
    "/projects/{project_id}/documents",
    response_model=List[DocumentSummary],
)
async def list_documents(
    project_id: int,
    document_type: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List documents in a project."""
    await _check_access(db, project_id, current_user.id)
    return await GenealogyResearchService.list_project_documents(
        db, project_id, document_type, search, skip, limit
    )


@router.get(
    "/projects/{project_id}/documents/{document_id}",
    response_model=DocumentResponse,
)
async def get_document(
    project_id: int,
    document_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get document details."""
    await _check_access(db, project_id, current_user.id)

    result = await db.execute(
        select(GenealogyDocument).where(
            and_(
                GenealogyDocument.id == document_id,
                GenealogyDocument.project_id == project_id,
            )
        )
    )
    doc = result.scalar_one_or_none()
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    return doc


@router.put(
    "/projects/{project_id}/documents/{document_id}",
    response_model=DocumentResponse,
)
async def update_document(
    project_id: int,
    document_id: int,
    update_data: DocumentUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Update document metadata or annotations."""
    await _check_access(db, project_id, current_user.id, ProjectRole.EDITOR)

    result = await db.execute(
        select(GenealogyDocument).where(
            and_(
                GenealogyDocument.id == document_id,
                GenealogyDocument.project_id == project_id,
            )
        )
    )
    doc = result.scalar_one_or_none()
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")

    for field, value in update_data.model_dump(exclude_unset=True).items():
        setattr(doc, field, value)

    await db.commit()
    await db.refresh(doc)
    return doc


@router.post(
    "/projects/{project_id}/documents/{document_id}/ocr",
    response_model=DocumentResponse,
)
async def process_document_ocr(
    project_id: int,
    document_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Trigger OCR processing for a document.
    In production, this would queue the OCR job. Here we simulate
    the OCR result being stored.
    """
    await _check_access(db, project_id, current_user.id, ProjectRole.EDITOR)

    result = await db.execute(
        select(GenealogyDocument).where(
            and_(
                GenealogyDocument.id == document_id,
                GenealogyDocument.project_id == project_id,
            )
        )
    )
    doc = result.scalar_one_or_none()
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")

    # Mark as processing - actual OCR would be async
    doc.status = "processing"
    await db.commit()
    await db.refresh(doc)
    return doc


@router.post(
    "/projects/{project_id}/document-links",
    response_model=PersonDocumentLinkResponse,
    status_code=status.HTTP_201_CREATED,
)
async def link_person_to_document(
    project_id: int,
    link_data: PersonDocumentLinkCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Link a person to a document."""
    await _check_access(db, project_id, current_user.id, ProjectRole.EDITOR)

    return await GenealogyResearchService.link_person_to_document(
        db,
        person_id=link_data.person_id,
        document_id=link_data.document_id,
        created_by=current_user.id,
        role_in_document=link_data.role_in_document,
        page_number=link_data.page_number,
        excerpt=link_data.excerpt,
        notes=link_data.notes,
    )


# ============================================================================
# TIMELINE
# ============================================================================


@router.post(
    "/projects/{project_id}/timeline-events",
    response_model=TimelineEventResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_timeline_event(
    project_id: int,
    event_data: TimelineEventCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Create a timeline event for a person."""
    await _check_access(db, project_id, current_user.id, ProjectRole.EDITOR)

    return await GenealogyResearchService.create_timeline_event(
        db,
        project_id=project_id,
        created_by=current_user.id,
        **event_data.model_dump(),
    )


@router.get(
    "/projects/{project_id}/persons/{person_id}/timeline",
    response_model=PersonTimelineResponse,
)
async def get_person_timeline(
    project_id: int,
    person_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get a person's timeline events."""
    await _check_access(db, project_id, current_user.id)

    person = await GenealogyResearchService.get_person(db, person_id)
    if not person or person.project_id != project_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Person not found")

    events = await GenealogyResearchService.get_person_timeline(db, person_id)
    return PersonTimelineResponse(
        person_id=person_id,
        person_name=f"{person.given_names} {person.surname or ''}".strip(),
        events=[TimelineEventResponse.model_validate(e) for e in events],
    )


@router.get(
    "/projects/{project_id}/family-timeline",
    response_model=FamilyTimelineResponse,
)
async def get_family_timeline(
    project_id: int,
    person_ids: str = Query(..., description="Comma-separated person IDs"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get a merged timeline for multiple family members."""
    await _check_access(db, project_id, current_user.id)

    ids = [int(pid.strip()) for pid in person_ids.split(",") if pid.strip()]
    events = await GenealogyResearchService.get_family_timeline(db, project_id, ids)

    return FamilyTimelineResponse(
        project_id=project_id,
        person_ids=ids,
        events=[TimelineEventResponse.model_validate(e) for e in events],
    )


@router.put(
    "/projects/{project_id}/timeline-events/{event_id}",
    response_model=TimelineEventResponse,
)
async def update_timeline_event(
    project_id: int,
    event_id: int,
    update_data: TimelineEventUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Update a timeline event."""
    await _check_access(db, project_id, current_user.id, ProjectRole.EDITOR)

    result = await db.execute(
        select(TimelineEvent).where(
            and_(
                TimelineEvent.id == event_id,
                TimelineEvent.project_id == project_id,
            )
        )
    )
    event = result.scalar_one_or_none()
    if not event:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Timeline event not found",
        )

    for field, value in update_data.model_dump(exclude_unset=True).items():
        setattr(event, field, value)

    await db.commit()
    await db.refresh(event)
    return event


@router.delete(
    "/projects/{project_id}/timeline-events/{event_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_timeline_event(
    project_id: int,
    event_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Delete a timeline event."""
    await _check_access(db, project_id, current_user.id, ProjectRole.EDITOR)

    result = await db.execute(
        select(TimelineEvent).where(
            and_(
                TimelineEvent.id == event_id,
                TimelineEvent.project_id == project_id,
            )
        )
    )
    event = result.scalar_one_or_none()
    if not event:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Timeline event not found",
        )

    await db.delete(event)
    await db.commit()
