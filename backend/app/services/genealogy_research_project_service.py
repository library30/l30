# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Genealogy research project and person operations."""

from datetime import datetime, timezone
from typing import Any, List, Optional
from sqlalchemy import and_, desc, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from ..models.genealogy_research import (
    GenealogyPerson,
    GenealogyResearchProject,
    ProjectCollaborator,
    ProjectRole,
)


class GenealogyProjectMixin:
    """Genealogy research project and person operations."""

    # ========================================================================
    # PROJECT MANAGEMENT
    # ========================================================================

    @staticmethod
    async def create_project(
        db: AsyncSession,
        owner_id: int,
        name: str,
        description: Optional[str] = None,
        is_public: bool = False,
        allow_join_requests: bool = True,
        default_license: str = "CC-BY-4.0",
    ) -> GenealogyResearchProject:
        project = GenealogyResearchProject(
            name=name,
            description=description,
            owner_id=owner_id,
            is_public=is_public,
            allow_join_requests=allow_join_requests,
            default_license=default_license,
        )
        db.add(project)
        await db.flush()

        # Add owner as OWNER collaborator
        collaborator = ProjectCollaborator(
            project_id=project.id,
            user_id=owner_id,
            role=ProjectRole.OWNER,
            accepted_at=datetime.now(timezone.utc),
            is_active=True,
        )
        db.add(collaborator)
        await db.commit()
        await db.refresh(project)
        return project

    @staticmethod
    async def get_project(db: AsyncSession, project_id: int) -> Optional[GenealogyResearchProject]:
        result = await db.execute(
            select(GenealogyResearchProject).where(GenealogyResearchProject.id == project_id)
        )
        return result.scalar_one_or_none()

    @staticmethod
    async def list_user_projects(
        db: AsyncSession, user_id: int, skip: int = 0, limit: int = 50
    ) -> List[GenealogyResearchProject]:
        result = await db.execute(
            select(GenealogyResearchProject)
            .join(
                ProjectCollaborator,
                and_(
                    ProjectCollaborator.project_id == GenealogyResearchProject.id,
                    ProjectCollaborator.user_id == user_id,
                    ProjectCollaborator.is_active == True,
                ),
            )
            .order_by(desc(GenealogyResearchProject.updated_at))
            .offset(skip)
            .limit(limit)
        )
        return list(result.scalars().all())

    @staticmethod
    async def check_project_access(
        db: AsyncSession,
        project_id: int,
        user_id: int,
        required_role: Optional[ProjectRole] = None,
    ) -> Optional[ProjectCollaborator]:
        query = select(ProjectCollaborator).where(
            and_(
                ProjectCollaborator.project_id == project_id,
                ProjectCollaborator.user_id == user_id,
                ProjectCollaborator.is_active == True,
            )
        )
        result = await db.execute(query)
        collaborator = result.scalar_one_or_none()

        if not collaborator:
            return None

        if required_role:
            role_hierarchy = {
                ProjectRole.VIEWER: 0,
                ProjectRole.EDITOR: 1,
                ProjectRole.ADMIN: 2,
                ProjectRole.OWNER: 3,
            }
            if role_hierarchy.get(collaborator.role, 0) < role_hierarchy.get(required_role, 0):
                return None

        return collaborator

    @staticmethod
    async def invite_collaborator(
        db: AsyncSession,
        project_id: int,
        user_id: int,
        role: ProjectRole,
        invited_by: int,
    ) -> ProjectCollaborator:
        collaborator = ProjectCollaborator(
            project_id=project_id,
            user_id=user_id,
            role=role,
            invited_by=invited_by,
            is_active=True,
            accepted_at=datetime.now(timezone.utc),
        )
        db.add(collaborator)
        await db.commit()
        await db.refresh(collaborator)
        return collaborator

    @staticmethod
    async def get_project_collaborators(
        db: AsyncSession, project_id: int
    ) -> List[ProjectCollaborator]:
        result = await db.execute(
            select(ProjectCollaborator)
            .where(
                and_(
                    ProjectCollaborator.project_id == project_id,
                    ProjectCollaborator.is_active == True,
                )
            )
            .order_by(ProjectCollaborator.role)
        )
        return list(result.scalars().all())

    # ========================================================================
    # PERSON MANAGEMENT
    # ========================================================================

    @staticmethod
    async def create_person(
        db: AsyncSession,
        project_id: int,
        created_by: int,
        **person_data: Any,
    ) -> GenealogyPerson:
        person = GenealogyPerson(project_id=project_id, created_by=created_by, **person_data)
        db.add(person)

        # Update project person count
        await db.execute(
            update(GenealogyResearchProject)
            .where(GenealogyResearchProject.id == project_id)
            .values(person_count=GenealogyResearchProject.person_count + 1)
        )

        await db.commit()
        await db.refresh(person)
        return person

    @staticmethod
    async def get_person(db: AsyncSession, person_id: int) -> Optional[GenealogyPerson]:
        result = await db.execute(select(GenealogyPerson).where(GenealogyPerson.id == person_id))
        return result.scalar_one_or_none()

    @staticmethod
    async def list_project_persons(
        db: AsyncSession,
        project_id: int,
        search: Optional[str] = None,
        skip: int = 0,
        limit: int = 100,
    ) -> List[GenealogyPerson]:
        query = select(GenealogyPerson).where(GenealogyPerson.project_id == project_id)

        if search:
            search_pattern = f"%{search}%"
            query = query.where(
                or_(
                    GenealogyPerson.given_names.ilike(search_pattern),
                    GenealogyPerson.surname.ilike(search_pattern),
                    GenealogyPerson.maiden_name.ilike(search_pattern),
                    GenealogyPerson.nickname.ilike(search_pattern),
                )
            )

        query = (
            query.order_by(GenealogyPerson.surname, GenealogyPerson.given_names)
            .offset(skip)
            .limit(limit)
        )

        result = await db.execute(query)
        return list(result.scalars().all())

    @staticmethod
    async def update_person(
        db: AsyncSession, person_id: int, **update_data: Any
    ) -> Optional[GenealogyPerson]:
        result = await db.execute(select(GenealogyPerson).where(GenealogyPerson.id == person_id))
        person = result.scalar_one_or_none()
        if not person:
            return None

        for field, value in update_data.items():
            if value is not None:
                setattr(person, field, value)

        await db.commit()
        await db.refresh(person)
        return person
