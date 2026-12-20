# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Genealogy research documents, timeline events, and research notes."""

from datetime import datetime, timezone
from typing import Any, List, Optional
from sqlalchemy import and_, desc, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from ..models.genealogy_research import (
    GenealogyDocument,
    GenealogyResearchProject,
    PersonDocumentLink,
    ResearchNote,
    TimelineEvent,
)


class GenealogyDocumentMixin:
    """Genealogy research documents, timeline events, and research notes."""

    # ========================================================================
    # DOCUMENT MANAGEMENT
    # ========================================================================

    @staticmethod
    async def create_document(
        db: AsyncSession,
        project_id: int,
        uploaded_by: int,
        **doc_data: Any,
    ) -> GenealogyDocument:
        document = GenealogyDocument(project_id=project_id, uploaded_by=uploaded_by, **doc_data)
        db.add(document)

        await db.execute(
            update(GenealogyResearchProject)
            .where(GenealogyResearchProject.id == project_id)
            .values(document_count=GenealogyResearchProject.document_count + 1)
        )

        await db.commit()
        await db.refresh(document)
        return document

    @staticmethod
    async def list_project_documents(
        db: AsyncSession,
        project_id: int,
        document_type: Optional[str] = None,
        search: Optional[str] = None,
        skip: int = 0,
        limit: int = 50,
    ) -> List[GenealogyDocument]:
        query = select(GenealogyDocument).where(GenealogyDocument.project_id == project_id)

        if document_type:
            query = query.where(GenealogyDocument.document_type == document_type)

        if search:
            search_pattern = f"%{search}%"
            query = query.where(
                or_(
                    GenealogyDocument.title.ilike(search_pattern),
                    GenealogyDocument.ocr_text.ilike(search_pattern),
                    GenealogyDocument.description.ilike(search_pattern),
                )
            )

        query = query.order_by(desc(GenealogyDocument.created_at)).offset(skip).limit(limit)
        result = await db.execute(query)
        return list(result.scalars().all())

    @staticmethod
    async def update_document_ocr(
        db: AsyncSession,
        document_id: int,
        ocr_text: str,
        ocr_confidence: float,
        ocr_language: str = "en",
    ) -> Optional[GenealogyDocument]:
        result = await db.execute(
            select(GenealogyDocument).where(GenealogyDocument.id == document_id)
        )
        doc = result.scalar_one_or_none()
        if not doc:
            return None

        doc.ocr_text = ocr_text
        doc.ocr_confidence = ocr_confidence
        doc.ocr_language = ocr_language
        doc.ocr_processed_at = datetime.now(timezone.utc)
        doc.status = "ocr_complete"

        await db.commit()
        await db.refresh(doc)
        return doc

    @staticmethod
    async def link_person_to_document(
        db: AsyncSession,
        person_id: int,
        document_id: int,
        created_by: int,
        role_in_document: Optional[str] = None,
        page_number: Optional[int] = None,
        excerpt: Optional[str] = None,
        notes: Optional[str] = None,
    ) -> PersonDocumentLink:
        link = PersonDocumentLink(
            person_id=person_id,
            document_id=document_id,
            created_by=created_by,
            role_in_document=role_in_document,
            page_number=page_number,
            excerpt=excerpt,
            notes=notes,
        )
        db.add(link)
        await db.commit()
        await db.refresh(link)
        return link

    # ========================================================================
    # TIMELINE EVENTS
    # ========================================================================

    @staticmethod
    async def create_timeline_event(
        db: AsyncSession,
        project_id: int,
        created_by: int,
        **event_data: Any,
    ) -> TimelineEvent:
        event = TimelineEvent(project_id=project_id, created_by=created_by, **event_data)
        db.add(event)
        await db.commit()
        await db.refresh(event)
        return event

    @staticmethod
    async def get_person_timeline(db: AsyncSession, person_id: int) -> List[TimelineEvent]:
        result = await db.execute(
            select(TimelineEvent)
            .where(TimelineEvent.person_id == person_id)
            .order_by(TimelineEvent.event_date_normalized)
        )
        return list(result.scalars().all())

    @staticmethod
    async def get_family_timeline(
        db: AsyncSession, project_id: int, person_ids: List[int]
    ) -> List[TimelineEvent]:
        result = await db.execute(
            select(TimelineEvent)
            .where(
                and_(
                    TimelineEvent.project_id == project_id,
                    TimelineEvent.person_id.in_(person_ids),
                )
            )
            .order_by(TimelineEvent.event_date_normalized)
        )
        return list(result.scalars().all())

    # ========================================================================
    # RESEARCH NOTES
    # ========================================================================

    @staticmethod
    async def create_research_note(
        db: AsyncSession,
        project_id: int,
        author_id: int,
        **note_data: Any,
    ) -> ResearchNote:
        note = ResearchNote(project_id=project_id, author_id=author_id, **note_data)
        db.add(note)
        await db.commit()
        await db.refresh(note)
        return note

    @staticmethod
    async def list_research_notes(
        db: AsyncSession,
        project_id: int,
        note_type: Optional[str] = None,
        person_id: Optional[int] = None,
        unresolved_only: bool = False,
        skip: int = 0,
        limit: int = 50,
    ) -> List[ResearchNote]:
        query = select(ResearchNote).where(ResearchNote.project_id == project_id)

        if note_type:
            query = query.where(ResearchNote.note_type == note_type)
        if person_id:
            query = query.where(ResearchNote.person_id == person_id)
        if unresolved_only:
            query = query.where(ResearchNote.is_resolved == False)

        query = (
            query.order_by(
                desc(ResearchNote.is_pinned),
                desc(ResearchNote.priority),
                desc(ResearchNote.created_at),
            )
            .offset(skip)
            .limit(limit)
        )

        result = await db.execute(query)
        return list(result.scalars().all())
