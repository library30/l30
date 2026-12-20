# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Genealogy research routes: research notes, record linking, DNA matching."""

from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import and_, desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from ...core.database import get_db
from ...models.genealogy_research import (
    DNAProfile,
    ProjectRole,
    RecordLink,
    ResearchNote,
)
from ...models.user import User
from ...schemas.genealogy_research import (
    DNAMatchCreate,
    DNAMatchResponse,
    DNAProfileCreate,
    DNAProfileResponse,
    RecordLinkResponse,
    RecordLinkReview,
    ResearchNoteCreate,
    ResearchNoteResponse,
    ResearchNoteUpdate,
)
from ...services.genealogy_research_service import GenealogyResearchService
from .auth import get_current_user
from .genealogy_research_helpers import _check_access

router = APIRouter()


# ============================================================================
# RESEARCH NOTES
# ============================================================================


@router.post(
    "/projects/{project_id}/notes",
    response_model=ResearchNoteResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_research_note(
    project_id: int,
    note_data: ResearchNoteCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Create a research note."""
    await _check_access(db, project_id, current_user.id, ProjectRole.EDITOR)

    return await GenealogyResearchService.create_research_note(
        db,
        project_id=project_id,
        author_id=current_user.id,
        **note_data.model_dump(),
    )


@router.get(
    "/projects/{project_id}/notes",
    response_model=List[ResearchNoteResponse],
)
async def list_research_notes(
    project_id: int,
    note_type: Optional[str] = Query(None),
    person_id: Optional[int] = Query(None),
    unresolved_only: bool = Query(False),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List research notes in a project."""
    await _check_access(db, project_id, current_user.id)
    return await GenealogyResearchService.list_research_notes(
        db, project_id, note_type, person_id, unresolved_only, skip, limit
    )


@router.put(
    "/projects/{project_id}/notes/{note_id}",
    response_model=ResearchNoteResponse,
)
async def update_research_note(
    project_id: int,
    note_id: int,
    update_data: ResearchNoteUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Update a research note."""
    await _check_access(db, project_id, current_user.id, ProjectRole.EDITOR)

    result = await db.execute(
        select(ResearchNote).where(
            and_(
                ResearchNote.id == note_id,
                ResearchNote.project_id == project_id,
            )
        )
    )
    note = result.scalar_one_or_none()
    if not note:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Research note not found",
        )

    for field, value in update_data.model_dump(exclude_unset=True).items():
        setattr(note, field, value)

    await db.commit()
    await db.refresh(note)
    return note


# ============================================================================
# RECORD LINKING ENGINE
# ============================================================================


@router.post(
    "/projects/{project_id}/record-links/analyze",
    response_model=List[RecordLinkResponse],
)
async def analyze_record_links(
    project_id: int,
    threshold: float = Query(0.6, ge=0.0, le=1.0),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Run the record linking engine to find potential matches
    between persons and documents based on similarity analysis.
    """
    await _check_access(db, project_id, current_user.id, ProjectRole.EDITOR)

    new_links = await GenealogyResearchService.find_potential_record_links(
        db, project_id, threshold
    )
    return new_links


@router.get(
    "/projects/{project_id}/record-links",
    response_model=List[RecordLinkResponse],
)
async def list_record_links(
    project_id: int,
    status_filter: Optional[str] = Query(None, alias="status"),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List record links for a project."""
    await _check_access(db, project_id, current_user.id)

    query = select(RecordLink).where(RecordLink.project_id == project_id)
    if status_filter:
        query = query.where(RecordLink.status == status_filter)

    query = query.order_by(desc(RecordLink.similarity_score)).offset(skip).limit(limit)
    result = await db.execute(query)
    return result.scalars().all()


@router.put(
    "/projects/{project_id}/record-links/{link_id}",
    response_model=RecordLinkResponse,
)
async def review_record_link(
    project_id: int,
    link_id: int,
    review: RecordLinkReview,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Review a suggested record link (confirm or reject)."""
    await _check_access(db, project_id, current_user.id, ProjectRole.EDITOR)

    link = await GenealogyResearchService.review_record_link(
        db, link_id, review.status, current_user.id, review.reviewer_notes
    )
    if not link:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Record link not found",
        )
    return link


# ============================================================================
# DNA MATCHING
# ============================================================================


@router.post(
    "/projects/{project_id}/dna-profiles",
    response_model=DNAProfileResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_dna_profile(
    project_id: int,
    profile_data: DNAProfileCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Create a DNA profile for a person."""
    await _check_access(db, project_id, current_user.id, ProjectRole.EDITOR)

    return await GenealogyResearchService.create_dna_profile(
        db,
        project_id=project_id,
        created_by=current_user.id,
        **profile_data.model_dump(),
    )


@router.get(
    "/projects/{project_id}/dna-profiles",
    response_model=List[DNAProfileResponse],
)
async def list_dna_profiles(
    project_id: int,
    person_id: Optional[int] = Query(None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List DNA profiles in a project."""
    await _check_access(db, project_id, current_user.id)

    query = select(DNAProfile).where(DNAProfile.project_id == project_id)
    if person_id:
        query = query.where(DNAProfile.person_id == person_id)

    result = await db.execute(query.order_by(desc(DNAProfile.created_at)))
    return result.scalars().all()


@router.post(
    "/projects/{project_id}/dna-matches",
    response_model=DNAMatchResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_dna_match(
    project_id: int,
    match_data: DNAMatchCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Record a DNA match between two profiles."""
    await _check_access(db, project_id, current_user.id, ProjectRole.EDITOR)

    return await GenealogyResearchService.create_dna_match(db, **match_data.model_dump())


@router.get(
    "/projects/{project_id}/dna-profiles/{profile_id}/matches",
    response_model=List[DNAMatchResponse],
)
async def get_dna_matches(
    project_id: int,
    profile_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get DNA matches for a profile."""
    await _check_access(db, project_id, current_user.id)
    return await GenealogyResearchService.get_dna_matches(db, profile_id)
