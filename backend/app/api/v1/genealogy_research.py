# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""
Genealogy Research Platform API Endpoints.

Comprehensive REST API for collaborative genealogy research:
- Research project CRUD with collaboration
- Person/family tree management
- Document management with OCR
- Timeline events
- Research notes
- Record linking engine
- DNA matching interface
- Research guidance AI
- External database references
- Search across all entities
"""

from typing import List

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import and_, desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from ...core.database import get_db
from ...models.genealogy_research import (
    GenealogyResearchProject,
    ProjectCollaborator,
    ProjectRole,
)
from ...models.user import User
from ...schemas.genealogy_research import (
    CollaboratorInvite,
    CollaboratorResponse,
    CollaboratorUpdate,
    ResearchProjectCreate,
    ResearchProjectResponse,
    ResearchProjectSummary,
    ResearchProjectUpdate,
)
from ...services.genealogy_research_service import GenealogyResearchService
from .auth import get_current_user
from .genealogy_research_helpers import _check_access
from .genealogy_research_person_routes import router as person_router
from .genealogy_research_document_routes import router as document_router
from .genealogy_research_notes_routes import router as notes_router
from .genealogy_research_guidance_routes import router as guidance_router

router = APIRouter(prefix="/genealogy/research", tags=["genealogy-research"])


# ============================================================================
# RESEARCH PROJECTS
# ============================================================================


@router.post(
    "/projects",
    response_model=ResearchProjectResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_research_project(
    project_data: ResearchProjectCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Create a new genealogy research project."""
    project = await GenealogyResearchService.create_project(
        db,
        owner_id=current_user.id,
        **project_data.model_dump(),
    )
    return project


@router.get("/projects", response_model=List[ResearchProjectSummary])
async def list_my_projects(
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List research projects the current user has access to."""
    return await GenealogyResearchService.list_user_projects(db, current_user.id, skip, limit)


@router.get("/projects/public", response_model=List[ResearchProjectSummary])
async def list_public_projects(
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
):
    """List publicly available research projects."""
    result = await db.execute(
        select(GenealogyResearchProject)
        .where(GenealogyResearchProject.is_public == True)
        .order_by(desc(GenealogyResearchProject.updated_at))
        .offset(skip)
        .limit(limit)
    )
    return result.scalars().all()


@router.get("/projects/{project_id}", response_model=ResearchProjectResponse)
async def get_research_project(
    project_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get research project details."""
    await _check_access(db, project_id, current_user.id)
    project = await GenealogyResearchService.get_project(db, project_id)
    return project


@router.put("/projects/{project_id}", response_model=ResearchProjectResponse)
async def update_research_project(
    project_id: int,
    update_data: ResearchProjectUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Update research project (admin/owner only)."""
    await _check_access(db, project_id, current_user.id, ProjectRole.ADMIN)

    project = await GenealogyResearchService.get_project(db, project_id)
    for field, value in update_data.model_dump(exclude_unset=True).items():
        setattr(project, field, value)

    await db.commit()
    await db.refresh(project)
    return project


@router.delete("/projects/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_research_project(
    project_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Delete a research project (owner only)."""
    await _check_access(db, project_id, current_user.id, ProjectRole.OWNER)

    project = await GenealogyResearchService.get_project(db, project_id)
    await db.delete(project)
    await db.commit()


# ============================================================================
# COLLABORATORS
# ============================================================================


@router.post(
    "/projects/{project_id}/collaborators",
    response_model=CollaboratorResponse,
    status_code=status.HTTP_201_CREATED,
)
async def invite_collaborator(
    project_id: int,
    invite: CollaboratorInvite,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Invite a user to collaborate on a project (admin/owner only)."""
    await _check_access(db, project_id, current_user.id, ProjectRole.ADMIN)

    # Check if user is already a collaborator
    existing = await GenealogyResearchService.check_project_access(db, project_id, invite.user_id)
    if existing:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="User is already a collaborator",
        )

    return await GenealogyResearchService.invite_collaborator(
        db, project_id, invite.user_id, invite.role, current_user.id
    )


@router.get(
    "/projects/{project_id}/collaborators",
    response_model=List[CollaboratorResponse],
)
async def list_collaborators(
    project_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List project collaborators."""
    await _check_access(db, project_id, current_user.id)
    return await GenealogyResearchService.get_project_collaborators(db, project_id)


@router.put(
    "/projects/{project_id}/collaborators/{user_id}",
    response_model=CollaboratorResponse,
)
async def update_collaborator_role(
    project_id: int,
    user_id: int,
    update: CollaboratorUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Update a collaborator's role (owner only)."""
    await _check_access(db, project_id, current_user.id, ProjectRole.OWNER)

    result = await db.execute(
        select(ProjectCollaborator).where(
            and_(
                ProjectCollaborator.project_id == project_id,
                ProjectCollaborator.user_id == user_id,
            )
        )
    )
    collab = result.scalar_one_or_none()
    if not collab:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Collaborator not found",
        )

    collab.role = update.role
    await db.commit()
    await db.refresh(collab)
    return collab


@router.delete(
    "/projects/{project_id}/collaborators/{user_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def remove_collaborator(
    project_id: int,
    user_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Remove a collaborator from a project (admin/owner or self-remove)."""
    if user_id != current_user.id:
        await _check_access(db, project_id, current_user.id, ProjectRole.ADMIN)

    result = await db.execute(
        select(ProjectCollaborator).where(
            and_(
                ProjectCollaborator.project_id == project_id,
                ProjectCollaborator.user_id == user_id,
            )
        )
    )
    collab = result.scalar_one_or_none()
    if not collab:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Collaborator not found",
        )

    if collab.role == ProjectRole.OWNER:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot remove the project owner",
        )

    collab.is_active = False
    await db.commit()


# Keep extracted route groups at the end to preserve FastAPI match order.
router.include_router(person_router)
router.include_router(document_router)
router.include_router(notes_router)
router.include_router(guidance_router)
