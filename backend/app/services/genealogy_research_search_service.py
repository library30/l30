# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Genealogy research search and dashboard."""

from typing import Any, Dict, List
from sqlalchemy import and_, desc, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from ..models.genealogy_research import (
    GenealogyDocument,
    GenealogyPerson,
    ProjectCollaborator,
    RecordLink,
    RecordLinkStatus,
    ResearchGuidanceSuggestion,
    ResearchNote,
)


class GenealogySearchMixin:
    """Genealogy research search and dashboard."""

    # ========================================================================
    # SEARCH
    # ========================================================================

    @staticmethod
    async def search_project(
        db: AsyncSession,
        project_id: int,
        query: str,
        search_persons: bool = True,
        search_documents: bool = True,
        search_notes: bool = True,
        limit: int = 50,
    ) -> List[Dict[str, Any]]:
        results = []
        search_pattern = f"%{query}%"

        if search_persons:
            persons_result = await db.execute(
                select(GenealogyPerson)
                .where(
                    and_(
                        GenealogyPerson.project_id == project_id,
                        or_(
                            GenealogyPerson.given_names.ilike(search_pattern),
                            GenealogyPerson.surname.ilike(search_pattern),
                            GenealogyPerson.maiden_name.ilike(search_pattern),
                            GenealogyPerson.nickname.ilike(search_pattern),
                            GenealogyPerson.biography.ilike(search_pattern),
                        ),
                    )
                )
                .limit(limit)
            )
            for person in persons_result.scalars().all():
                results.append(
                    {
                        "result_type": "person",
                        "id": person.id,
                        "title": f"{person.given_names} {person.surname or ''}",
                        "snippet": person.biography[:200] if person.biography else None,
                        "project_id": project_id,
                        "relevance_score": 1.0,
                    }
                )

        if search_documents:
            docs_result = await db.execute(
                select(GenealogyDocument)
                .where(
                    and_(
                        GenealogyDocument.project_id == project_id,
                        or_(
                            GenealogyDocument.title.ilike(search_pattern),
                            GenealogyDocument.description.ilike(search_pattern),
                            GenealogyDocument.ocr_text.ilike(search_pattern),
                        ),
                    )
                )
                .limit(limit)
            )
            for doc in docs_result.scalars().all():
                results.append(
                    {
                        "result_type": "document",
                        "id": doc.id,
                        "title": doc.title,
                        "snippet": doc.description[:200] if doc.description else None,
                        "project_id": project_id,
                        "relevance_score": 0.9,
                    }
                )

        if search_notes:
            notes_result = await db.execute(
                select(ResearchNote)
                .where(
                    and_(
                        ResearchNote.project_id == project_id,
                        or_(
                            ResearchNote.title.ilike(search_pattern),
                            ResearchNote.content.ilike(search_pattern),
                        ),
                    )
                )
                .limit(limit)
            )
            for note in notes_result.scalars().all():
                results.append(
                    {
                        "result_type": "note",
                        "id": note.id,
                        "title": note.title,
                        "snippet": note.content[:200] if note.content else None,
                        "project_id": project_id,
                        "relevance_score": 0.8,
                    }
                )

        # Sort by relevance
        results.sort(key=lambda r: r["relevance_score"], reverse=True)
        return results[:limit]

    # ========================================================================
    # DASHBOARD
    # ========================================================================

    @staticmethod
    async def get_project_dashboard(db: AsyncSession, project_id: int) -> Dict[str, Any]:
        # Recent persons
        persons_result = await db.execute(
            select(GenealogyPerson)
            .where(GenealogyPerson.project_id == project_id)
            .order_by(desc(GenealogyPerson.updated_at))
            .limit(5)
        )
        recent_persons = list(persons_result.scalars().all())

        # Recent documents
        docs_result = await db.execute(
            select(GenealogyDocument)
            .where(GenealogyDocument.project_id == project_id)
            .order_by(desc(GenealogyDocument.created_at))
            .limit(5)
        )
        recent_documents = list(docs_result.scalars().all())

        # Pending record links
        links_count_result = await db.execute(
            select(func.count(RecordLink.id)).where(
                and_(
                    RecordLink.project_id == project_id,
                    RecordLink.status == RecordLinkStatus.SUGGESTED,
                )
            )
        )
        pending_links = links_count_result.scalar() or 0

        # Unresolved notes
        notes_count_result = await db.execute(
            select(func.count(ResearchNote.id)).where(
                and_(
                    ResearchNote.project_id == project_id,
                    ResearchNote.is_resolved == False,
                )
            )
        )
        unresolved_notes = notes_count_result.scalar() or 0

        # Active guidance
        guidance_result = await db.execute(
            select(ResearchGuidanceSuggestion)
            .where(
                and_(
                    ResearchGuidanceSuggestion.project_id == project_id,
                    ResearchGuidanceSuggestion.is_dismissed == False,
                    ResearchGuidanceSuggestion.is_completed == False,
                )
            )
            .order_by(desc(ResearchGuidanceSuggestion.priority))
            .limit(5)
        )
        active_guidance = list(guidance_result.scalars().all())

        # Collaborator count
        collab_count_result = await db.execute(
            select(func.count(ProjectCollaborator.id)).where(
                and_(
                    ProjectCollaborator.project_id == project_id,
                    ProjectCollaborator.is_active == True,
                )
            )
        )
        collaborator_count = collab_count_result.scalar() or 0

        return {
            "recent_persons": recent_persons,
            "recent_documents": recent_documents,
            "pending_record_links": pending_links,
            "unresolved_notes": unresolved_notes,
            "active_guidance": active_guidance,
            "collaborator_count": collaborator_count,
        }
