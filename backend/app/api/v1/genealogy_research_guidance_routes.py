# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Genealogy research routes: research guidance, external references, search, dashboard."""

from datetime import datetime, timezone
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from ...core.database import get_db
from ...models.genealogy_research import (
    ProjectRole,
    ResearchGuidanceSuggestion,
)
from ...models.user import User
from ...schemas.genealogy_research import (
    DocumentSummary,
    ExternalReferenceCreate,
    ExternalReferenceResponse,
    GenealogySearchQuery,
    GenealogySearchResponse,
    GenealogySearchResult,
    PersonSummary,
    ResearchGuidanceResponse,
    ResearchProjectDashboard,
    ResearchProjectResponse,
)
from ...services.genealogy_research_service import GenealogyResearchService
from .auth import get_current_user
from .genealogy_research_helpers import _check_access

router = APIRouter()


# ============================================================================
# RESEARCH GUIDANCE
# ============================================================================


@router.post(
    "/projects/{project_id}/guidance/generate",
    response_model=List[ResearchGuidanceResponse],
)
async def generate_research_guidance(
    project_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Generate AI research guidance suggestions for a project."""
    await _check_access(db, project_id, current_user.id, ProjectRole.EDITOR)

    return await GenealogyResearchService.generate_research_suggestions(db, project_id)


@router.get(
    "/projects/{project_id}/guidance",
    response_model=List[ResearchGuidanceResponse],
)
async def list_research_guidance(
    project_id: int,
    person_id: Optional[int] = Query(None),
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List active research guidance suggestions."""
    await _check_access(db, project_id, current_user.id)
    return await GenealogyResearchService.get_active_suggestions(
        db, project_id, person_id, skip, limit
    )


@router.put(
    "/projects/{project_id}/guidance/{suggestion_id}/dismiss",
    response_model=ResearchGuidanceResponse,
)
async def dismiss_guidance(
    project_id: int,
    suggestion_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Dismiss a research guidance suggestion."""
    await _check_access(db, project_id, current_user.id, ProjectRole.EDITOR)

    result = await db.execute(
        select(ResearchGuidanceSuggestion).where(
            and_(
                ResearchGuidanceSuggestion.id == suggestion_id,
                ResearchGuidanceSuggestion.project_id == project_id,
            )
        )
    )
    suggestion = result.scalar_one_or_none()
    if not suggestion:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Suggestion not found",
        )

    suggestion.is_dismissed = True
    await db.commit()
    await db.refresh(suggestion)
    return suggestion


@router.put(
    "/projects/{project_id}/guidance/{suggestion_id}/complete",
    response_model=ResearchGuidanceResponse,
)
async def complete_guidance(
    project_id: int,
    suggestion_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Mark a research guidance suggestion as completed."""
    await _check_access(db, project_id, current_user.id, ProjectRole.EDITOR)

    result = await db.execute(
        select(ResearchGuidanceSuggestion).where(
            and_(
                ResearchGuidanceSuggestion.id == suggestion_id,
                ResearchGuidanceSuggestion.project_id == project_id,
            )
        )
    )
    suggestion = result.scalar_one_or_none()
    if not suggestion:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Suggestion not found",
        )

    suggestion.is_completed = True
    suggestion.completed_by = current_user.id
    suggestion.completed_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(suggestion)
    return suggestion


# ============================================================================
# EXTERNAL REFERENCES
# ============================================================================


@router.post(
    "/projects/{project_id}/external-references",
    response_model=ExternalReferenceResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_external_reference(
    project_id: int,
    ref_data: ExternalReferenceCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Create a reference to an external genealogy database record."""
    await _check_access(db, project_id, current_user.id, ProjectRole.EDITOR)

    return await GenealogyResearchService.create_external_reference(
        db,
        project_id=project_id,
        created_by=current_user.id,
        **ref_data.model_dump(),
    )


@router.get(
    "/projects/{project_id}/persons/{person_id}/external-references",
    response_model=List[ExternalReferenceResponse],
)
async def get_person_external_references(
    project_id: int,
    person_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get external database references for a person."""
    await _check_access(db, project_id, current_user.id)
    return await GenealogyResearchService.get_person_external_references(db, person_id)


# ============================================================================
# SEARCH
# ============================================================================


@router.post(
    "/projects/{project_id}/search",
    response_model=GenealogySearchResponse,
)
async def search_project(
    project_id: int,
    search_query: GenealogySearchQuery,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Search across all entities in a project."""
    await _check_access(db, project_id, current_user.id)

    results = await GenealogyResearchService.search_project(
        db,
        project_id,
        search_query.query,
        search_query.search_persons,
        search_query.search_documents,
        search_query.search_notes,
    )

    return GenealogySearchResponse(
        query=search_query.query,
        total_results=len(results),
        results=[GenealogySearchResult(**r) for r in results],
    )


# ============================================================================
# DASHBOARD
# ============================================================================


@router.get(
    "/projects/{project_id}/dashboard",
    response_model=ResearchProjectDashboard,
)
async def get_project_dashboard(
    project_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get the research project dashboard with summary data."""
    await _check_access(db, project_id, current_user.id)

    project = await GenealogyResearchService.get_project(db, project_id)
    dashboard = await GenealogyResearchService.get_project_dashboard(db, project_id)

    return ResearchProjectDashboard(
        project=ResearchProjectResponse.model_validate(project),
        recent_persons=[PersonSummary.model_validate(p) for p in dashboard["recent_persons"]],
        recent_documents=[DocumentSummary.model_validate(d) for d in dashboard["recent_documents"]],
        pending_record_links=dashboard["pending_record_links"],
        unresolved_notes=dashboard["unresolved_notes"],
        active_guidance=[
            ResearchGuidanceResponse.model_validate(g) for g in dashboard["active_guidance"]
        ],
        collaborator_count=dashboard["collaborator_count"],
    )
