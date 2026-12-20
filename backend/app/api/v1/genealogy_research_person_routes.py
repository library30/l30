# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Genealogy research routes: persons, relationships, family tree."""

from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from ...core.database import get_db
from ...models.genealogy_research import (
    FamilyRelationship,
    ProjectRole,
)
from ...models.user import User
from ...schemas.genealogy_research import (
    FamilyTreeResponse,
    FamilyTreeNode,
    PersonCreate,
    PersonResponse,
    PersonSummary,
    PersonUpdate,
    RelationshipCreate,
    RelationshipResponse,
)
from ...services.genealogy_research_service import GenealogyResearchService
from .auth import get_current_user
from .genealogy_research_helpers import _check_access

router = APIRouter()


# ============================================================================
# PERSONS (Family Tree Members)
# ============================================================================


@router.post(
    "/projects/{project_id}/persons",
    response_model=PersonResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_person(
    project_id: int,
    person_data: PersonCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Add a new person to the family tree."""
    await _check_access(db, project_id, current_user.id, ProjectRole.EDITOR)

    return await GenealogyResearchService.create_person(
        db,
        project_id=project_id,
        created_by=current_user.id,
        **person_data.model_dump(),
    )


@router.get(
    "/projects/{project_id}/persons",
    response_model=List[PersonSummary],
)
async def list_persons(
    project_id: int,
    search: Optional[str] = Query(None),
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List persons in a research project."""
    await _check_access(db, project_id, current_user.id)
    return await GenealogyResearchService.list_project_persons(db, project_id, search, skip, limit)


@router.get(
    "/projects/{project_id}/persons/{person_id}",
    response_model=PersonResponse,
)
async def get_person(
    project_id: int,
    person_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get a person's full details."""
    await _check_access(db, project_id, current_user.id)

    person = await GenealogyResearchService.get_person(db, person_id)
    if not person or person.project_id != project_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Person not found")
    return person


@router.put(
    "/projects/{project_id}/persons/{person_id}",
    response_model=PersonResponse,
)
async def update_person(
    project_id: int,
    person_id: int,
    person_data: PersonUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Update a person's details."""
    await _check_access(db, project_id, current_user.id, ProjectRole.EDITOR)

    person = await GenealogyResearchService.get_person(db, person_id)
    if not person or person.project_id != project_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Person not found")

    updated = await GenealogyResearchService.update_person(
        db, person_id, **person_data.model_dump(exclude_unset=True)
    )
    return updated


@router.delete(
    "/projects/{project_id}/persons/{person_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_person(
    project_id: int,
    person_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Delete a person from the project."""
    await _check_access(db, project_id, current_user.id, ProjectRole.EDITOR)

    person = await GenealogyResearchService.get_person(db, person_id)
    if not person or person.project_id != project_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Person not found")

    await db.delete(person)
    await db.commit()


# ============================================================================
# RELATIONSHIPS
# ============================================================================


@router.post(
    "/projects/{project_id}/relationships",
    response_model=RelationshipResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_relationship(
    project_id: int,
    rel_data: RelationshipCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Create a family relationship between two persons."""
    await _check_access(db, project_id, current_user.id, ProjectRole.EDITOR)

    # Verify both persons belong to this project
    for pid in [rel_data.person1_id, rel_data.person2_id]:
        person = await GenealogyResearchService.get_person(db, pid)
        if not person or person.project_id != project_id:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Person {pid} not found in this project",
            )

    return await GenealogyResearchService.create_relationship(
        db,
        project_id=project_id,
        created_by=current_user.id,
        **rel_data.model_dump(),
    )


@router.get(
    "/projects/{project_id}/persons/{person_id}/relationships",
    response_model=List[RelationshipResponse],
)
async def get_person_relationships(
    project_id: int,
    person_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get all relationships for a person."""
    await _check_access(db, project_id, current_user.id)
    return await GenealogyResearchService.get_person_relationships(db, person_id)


@router.delete(
    "/projects/{project_id}/relationships/{relationship_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_relationship(
    project_id: int,
    relationship_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Delete a family relationship."""
    await _check_access(db, project_id, current_user.id, ProjectRole.EDITOR)

    result = await db.execute(
        select(FamilyRelationship).where(
            and_(
                FamilyRelationship.id == relationship_id,
                FamilyRelationship.project_id == project_id,
            )
        )
    )
    rel = result.scalar_one_or_none()
    if not rel:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Relationship not found",
        )

    await db.delete(rel)
    await db.commit()


# ============================================================================
# FAMILY TREE
# ============================================================================


@router.get(
    "/projects/{project_id}/tree",
    response_model=FamilyTreeResponse,
)
async def get_family_tree(
    project_id: int,
    root_person_id: Optional[int] = Query(None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get the complete family tree for visualization."""
    await _check_access(db, project_id, current_user.id)

    tree_data = await GenealogyResearchService.build_family_tree(db, project_id, root_person_id)

    # Convert to response format
    nodes = []
    for person_id, node_data in tree_data["nodes"].items():
        person = node_data["person"]
        nodes.append(
            FamilyTreeNode(
                person=PersonSummary(
                    id=person.id,
                    given_names=person.given_names,
                    surname=person.surname,
                    birth_date=person.birth_date,
                    death_date=person.death_date,
                    gender=str(person.gender) if person.gender else None,
                    is_living=person.is_living,
                    profile_photo_url=person.profile_photo_url,
                    confidence_level=person.confidence_level,
                ),
                parents=node_data["parents"],
                children=node_data["children"],
                spouses=node_data["spouses"],
                siblings=node_data["siblings"],
            )
        )

    return FamilyTreeResponse(
        project_id=project_id,
        root_person_id=root_person_id,
        nodes=nodes,
        relationships=[RelationshipResponse.model_validate(r) for r in tree_data["relationships"]],
        generation_count=tree_data["generation_count"],
        person_count=tree_data["person_count"],
    )
