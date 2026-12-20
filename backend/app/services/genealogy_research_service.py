# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
import json
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from rapidfuzz import fuzz
from sqlalchemy import and_, desc, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models.genealogy_research import (
    FamilyRelationship,
    GenealogyDocument,
    GenealogyPerson,
    PersonDocumentLink,
    RecordLink,
    RecordLinkStatus,
    RelationshipType,
)
from app.services.genealogy_research_project_service import GenealogyProjectMixin
from app.services.genealogy_research_document_service import GenealogyDocumentMixin
from app.services.genealogy_research_guidance_service import GenealogyGuidanceMixin
from app.services.genealogy_research_search_service import GenealogySearchMixin


class GenealogyResearchService(
    GenealogyProjectMixin,
    GenealogyDocumentMixin,
    GenealogyGuidanceMixin,
    GenealogySearchMixin,
):
    # ========================================================================
    # FAMILY RELATIONSHIPS
    # ========================================================================

    @staticmethod
    async def create_relationship(
        db: AsyncSession,
        project_id: int,
        created_by: int,
        **rel_data: Any,
    ) -> FamilyRelationship:
        relationship = FamilyRelationship(project_id=project_id, created_by=created_by, **rel_data)
        db.add(relationship)
        await db.commit()
        await db.refresh(relationship)
        return relationship

    @staticmethod
    async def get_person_relationships(
        db: AsyncSession, person_id: int
    ) -> List[FamilyRelationship]:
        result = await db.execute(
            select(FamilyRelationship).where(
                or_(
                    FamilyRelationship.person1_id == person_id,
                    FamilyRelationship.person2_id == person_id,
                )
            )
        )
        return list(result.scalars().all())

    @staticmethod
    async def build_family_tree(
        db: AsyncSession, project_id: int, root_person_id: Optional[int] = None
    ) -> Dict[str, Any]:
        # Get all persons in the project
        persons_result = await db.execute(
            select(GenealogyPerson).where(GenealogyPerson.project_id == project_id)
        )
        persons = list(persons_result.scalars().all())

        # Get all relationships
        rels_result = await db.execute(
            select(FamilyRelationship).where(FamilyRelationship.project_id == project_id)
        )
        relationships = list(rels_result.scalars().all())

        # Build adjacency data
        nodes = {}
        for person in persons:
            nodes[person.id] = {
                "person": person,
                "parents": [],
                "children": [],
                "spouses": [],
                "siblings": [],
            }

        for rel in relationships:
            p1 = rel.person1_id
            p2 = rel.person2_id

            if rel.relationship_type == RelationshipType.PARENT_CHILD:
                if p1 in nodes:
                    nodes[p1]["children"].append(p2)
                if p2 in nodes:
                    nodes[p2]["parents"].append(p1)
            elif rel.relationship_type == RelationshipType.SPOUSE:
                if p1 in nodes:
                    nodes[p1]["spouses"].append(p2)
                if p2 in nodes:
                    nodes[p2]["spouses"].append(p1)
            elif rel.relationship_type == RelationshipType.SIBLING:
                if p1 in nodes:
                    nodes[p1]["siblings"].append(p2)
                if p2 in nodes:
                    nodes[p2]["siblings"].append(p1)

        # Calculate generation count
        generation_count = GenealogyResearchService._calculate_generations(nodes, root_person_id)

        return {
            "project_id": project_id,
            "root_person_id": root_person_id,
            "nodes": nodes,
            "relationships": relationships,
            "generation_count": generation_count,
            "person_count": len(persons),
        }

    @staticmethod
    def _calculate_generations(nodes: Dict[int, Dict], root_id: Optional[int]) -> int:
        if not nodes or not root_id or root_id not in nodes:
            return 0

        visited = set()
        max_depth = 0

        def dfs(person_id: int, depth: int, direction: str) -> None:
            nonlocal max_depth
            if person_id in visited:
                return
            visited.add(person_id)
            max_depth = max(max_depth, depth)

            node = nodes.get(person_id, {})
            if direction in ("up", "both"):
                for parent_id in node.get("parents", []):
                    dfs(parent_id, depth + 1, "up")
            if direction in ("down", "both"):
                for child_id in node.get("children", []):
                    dfs(child_id, depth + 1, "down")

        dfs(root_id, 0, "up")
        up_depth = max_depth

        visited.clear()
        max_depth = 0
        dfs(root_id, 0, "down")

        return up_depth + max_depth + 1

    # ========================================================================
    # RECORD LINKING ENGINE
    # ========================================================================

    @staticmethod
    async def find_potential_record_links(
        db: AsyncSession, project_id: int, threshold: float = 0.6
    ) -> List[RecordLink]:
        # Get all persons
        persons_result = await db.execute(
            select(GenealogyPerson).where(GenealogyPerson.project_id == project_id)
        )
        persons = list(persons_result.scalars().all())

        # Get all documents with OCR text
        docs_result = await db.execute(
            select(GenealogyDocument).where(
                and_(
                    GenealogyDocument.project_id == project_id,
                    GenealogyDocument.ocr_text.isnot(None),
                )
            )
        )
        documents = list(docs_result.scalars().all())

        # Get existing links to avoid duplicates
        existing_result = await db.execute(
            select(RecordLink).where(RecordLink.project_id == project_id)
        )
        existing_links = set()
        for link in existing_result.scalars().all():
            key = (
                link.source_person_id,
                link.target_document_id,
            )
            existing_links.add(key)

        new_links = []

        # Match persons to documents
        for person in persons:
            for doc in documents:
                if (person.id, doc.id) in existing_links:
                    continue

                score, reasons, fields = (
                    GenealogyResearchService._calculate_person_document_similarity(person, doc)
                )

                if score >= threshold:
                    link = RecordLink(
                        project_id=project_id,
                        source_person_id=person.id,
                        target_document_id=doc.id,
                        similarity_score=score,
                        match_reasons=json.dumps(reasons),
                        matched_fields=json.dumps(fields),
                        status=RecordLinkStatus.SUGGESTED,
                    )
                    db.add(link)
                    new_links.append(link)

        # Match persons to each other (potential duplicate detection)
        for i, p1 in enumerate(persons):
            for p2 in persons[i + 1 :]:
                key_fwd = (p1.id, p2.id)
                if key_fwd in existing_links:
                    continue

                score, reasons, fields = GenealogyResearchService._calculate_person_similarity(
                    p1, p2
                )

                if score >= threshold:
                    link = RecordLink(
                        project_id=project_id,
                        source_person_id=p1.id,
                        target_person_id=p2.id,
                        similarity_score=score,
                        match_reasons=json.dumps(reasons),
                        matched_fields=json.dumps(fields),
                        status=RecordLinkStatus.SUGGESTED,
                    )
                    db.add(link)
                    new_links.append(link)

        if new_links:
            await db.commit()

        return new_links

    @staticmethod
    def _calculate_person_document_similarity(
        person: GenealogyPerson, document: GenealogyDocument
    ) -> Tuple[float, List[str], Dict[str, float]]:
        reasons = []
        fields = {}
        scores = []

        ocr_text = (document.ocr_text or "").lower()
        if not ocr_text:
            return 0.0, [], {}

        # Name matching
        full_name = f"{person.given_names} {person.surname or ''}".strip().lower()
        name_score = fuzz.partial_ratio(full_name, ocr_text) / 100.0
        if name_score > 0.7:
            reasons.append("name_match")
            fields["name"] = round(name_score, 2)
            scores.append(name_score * 0.5)  # Name is weighted 50%

        # Surname matching
        if person.surname:
            surname_score = fuzz.partial_ratio(person.surname.lower(), ocr_text) / 100.0
            if surname_score > 0.8:
                reasons.append("surname_match")
                fields["surname"] = round(surname_score, 2)
                scores.append(surname_score * 0.2)

        # Date matching
        if person.birth_date:
            date_str = person.birth_date.lower()
            if date_str in ocr_text:
                reasons.append("birth_date_match")
                fields["birth_date"] = 1.0
                scores.append(0.15)

        # Location matching
        if person.birth_place:
            place_score = fuzz.partial_ratio(person.birth_place.lower(), ocr_text) / 100.0
            if place_score > 0.7:
                reasons.append("location_match")
                fields["location"] = round(place_score, 2)
                scores.append(place_score * 0.15)

        total = sum(scores) if scores else 0.0
        return min(total, 1.0), reasons, fields

    @staticmethod
    def _calculate_person_similarity(
        p1: GenealogyPerson, p2: GenealogyPerson
    ) -> Tuple[float, List[str], Dict[str, float]]:
        reasons = []
        fields = {}
        scores = []

        # Name matching
        name1 = f"{p1.given_names} {p1.surname or ''}".strip().lower()
        name2 = f"{p2.given_names} {p2.surname or ''}".strip().lower()
        name_score = fuzz.ratio(name1, name2) / 100.0
        if name_score > 0.8:
            reasons.append("name_similarity")
            fields["name"] = round(name_score, 2)
            scores.append(name_score * 0.4)

        # Birth date matching
        if p1.birth_date and p2.birth_date:
            if p1.birth_date == p2.birth_date:
                reasons.append("same_birth_date")
                fields["birth_date"] = 1.0
                scores.append(0.25)
            else:
                date_score = fuzz.ratio(p1.birth_date, p2.birth_date) / 100.0
                if date_score > 0.7:
                    reasons.append("similar_birth_date")
                    fields["birth_date"] = round(date_score, 2)
                    scores.append(date_score * 0.15)

        # Birth place matching
        if p1.birth_place and p2.birth_place:
            place_score = fuzz.ratio(p1.birth_place.lower(), p2.birth_place.lower()) / 100.0
            if place_score > 0.7:
                reasons.append("similar_birth_place")
                fields["birth_place"] = round(place_score, 2)
                scores.append(place_score * 0.2)

        # Gender match
        if p1.gender and p2.gender and p1.gender == p2.gender:
            reasons.append("same_gender")
            fields["gender"] = 1.0
            scores.append(0.1)

        total = sum(scores) if scores else 0.0
        return min(total, 1.0), reasons, fields

    @staticmethod
    async def get_pending_record_links(
        db: AsyncSession, project_id: int, skip: int = 0, limit: int = 50
    ) -> List[RecordLink]:
        result = await db.execute(
            select(RecordLink)
            .where(
                and_(
                    RecordLink.project_id == project_id,
                    RecordLink.status == RecordLinkStatus.SUGGESTED,
                )
            )
            .order_by(desc(RecordLink.similarity_score))
            .offset(skip)
            .limit(limit)
        )
        return list(result.scalars().all())

    @staticmethod
    async def review_record_link(
        db: AsyncSession,
        link_id: int,
        status: RecordLinkStatus,
        reviewed_by: int,
        notes: Optional[str] = None,
    ) -> Optional[RecordLink]:
        result = await db.execute(select(RecordLink).where(RecordLink.id == link_id))
        link = result.scalar_one_or_none()
        if not link:
            return None

        link.status = status
        link.reviewed_by = reviewed_by
        link.reviewed_at = datetime.now(timezone.utc)
        link.reviewer_notes = notes

        # If confirmed and it links a person to a document, create the link
        if (
            status == RecordLinkStatus.CONFIRMED
            and link.source_person_id
            and link.target_document_id
        ):
            existing = await db.execute(
                select(PersonDocumentLink).where(
                    and_(
                        PersonDocumentLink.person_id == link.source_person_id,
                        PersonDocumentLink.document_id == link.target_document_id,
                    )
                )
            )
            if not existing.scalar_one_or_none():
                doc_link = PersonDocumentLink(
                    person_id=link.source_person_id,
                    document_id=link.target_document_id,
                    created_by=reviewed_by,
                    notes="Auto-linked via record linking engine",
                )
                db.add(doc_link)

        await db.commit()
        await db.refresh(link)
        return link
