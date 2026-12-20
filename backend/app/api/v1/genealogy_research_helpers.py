# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Project access check shared by the genealogy research route modules."""

from typing import Optional

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from ...models.genealogy_research import (
    ProjectCollaborator,
    ProjectRole,
)
from ...services.genealogy_research_service import GenealogyResearchService


# ============================================================================
# HELPER: project access check
# ============================================================================


async def _check_access(
    db: AsyncSession,
    project_id: int,
    user_id: int,
    required_role: Optional[ProjectRole] = None,
) -> ProjectCollaborator:
    # Also allow if project is public and user just wants to view
    project = await GenealogyResearchService.get_project(db, project_id)
    if not project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Research project not found",
        )

    collab = await GenealogyResearchService.check_project_access(
        db, project_id, user_id, required_role
    )
    if not collab:
        if project.is_public and required_role is None:
            # Allow public read access - create a fake viewer collaborator
            fake = ProjectCollaborator()
            fake.role = ProjectRole.VIEWER
            return fake
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have access to this research project",
        )
    return collab
