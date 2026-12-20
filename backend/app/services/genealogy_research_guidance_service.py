# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Genealogy research guidance, DNA matching, and external references."""

import json
from typing import Any, List, Optional
from sqlalchemy import and_, desc, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from ..models.genealogy_research import (
    DNAMatch,
    DNAProfile,
    ExternalDatabaseSource,
    ExternalRecordReference,
    FamilyRelationship,
    GenealogyPerson,
    RelationshipType,
    ResearchGuidanceSuggestion,
    ResearchGuidanceType,
)


class GenealogyGuidanceMixin:
    """Genealogy research guidance, DNA matching, and external references."""

    # ========================================================================
    # RESEARCH GUIDANCE AI
    # ========================================================================

    @staticmethod
    async def generate_research_suggestions(
        db: AsyncSession, project_id: int
    ) -> List[ResearchGuidanceSuggestion]:
        # Get all persons
        persons_result = await db.execute(
            select(GenealogyPerson).where(GenealogyPerson.project_id == project_id)
        )
        persons = list(persons_result.scalars().all())

        # Get existing suggestions to avoid duplicates
        existing_result = await db.execute(
            select(ResearchGuidanceSuggestion).where(
                and_(
                    ResearchGuidanceSuggestion.project_id == project_id,
                    ResearchGuidanceSuggestion.is_dismissed == False,
                    ResearchGuidanceSuggestion.is_completed == False,
                )
            )
        )
        existing_titles = {s.title for s in existing_result.scalars().all()}

        suggestions = []

        for person in persons:
            full_name = f"{person.given_names} {person.surname or ''}".strip()

            # Suggest vital records for missing birth info
            if not person.birth_date:
                title = f"Find birth record for {full_name}"
                if title not in existing_titles:
                    suggestion = ResearchGuidanceSuggestion(
                        project_id=project_id,
                        person_id=person.id,
                        suggestion_type=ResearchGuidanceType.NEXT_RECORD,
                        title=title,
                        description=f"No birth date found for {full_name}. Search vital records, church baptismal records, or census data to establish birth date.",
                        rationale="Birth dates are fundamental anchoring data for genealogy research.",
                        suggested_database=ExternalDatabaseSource.FAMILYSEARCH,
                        suggested_record_type="vital_records",
                        suggested_search_terms=json.dumps([full_name, person.surname or ""]),
                        priority=2,
                    )
                    db.add(suggestion)
                    suggestions.append(suggestion)

            # Suggest parent search for orphan persons
            rels_result = await db.execute(
                select(FamilyRelationship).where(
                    and_(
                        FamilyRelationship.person2_id == person.id,
                        FamilyRelationship.relationship_type == RelationshipType.PARENT_CHILD,
                    )
                )
            )
            parents = list(rels_result.scalars().all())

            if not parents and not person.is_living:
                title = f"Identify parents of {full_name}"
                if title not in existing_titles:
                    desc_text = f"No parents linked for {full_name}."
                    if person.birth_place:
                        desc_text += f" Search records in {person.birth_place}."
                    if person.birth_date:
                        desc_text += f" Focus on records around {person.birth_date}."
                    desc_text += " Check census records, birth certificates, and church records."

                    suggestion = ResearchGuidanceSuggestion(
                        project_id=project_id,
                        person_id=person.id,
                        suggestion_type=ResearchGuidanceType.NEXT_RECORD,
                        title=title,
                        description=desc_text,
                        rationale="Extending the family tree upward through parental connections.",
                        suggested_database=ExternalDatabaseSource.FAMILYSEARCH,
                        suggested_record_type="census",
                        suggested_location=person.birth_place,
                        priority=1,
                    )
                    db.add(suggestion)
                    suggestions.append(suggestion)

            # Suggest alternate spelling search
            if person.surname and not person.alternate_names:
                title = f"Check alternate spellings for {person.surname}"
                if title not in existing_titles:
                    suggestion = ResearchGuidanceSuggestion(
                        project_id=project_id,
                        person_id=person.id,
                        suggestion_type=ResearchGuidanceType.ALTERNATE_SPELLING,
                        title=title,
                        description=f"The surname '{person.surname}' may have alternate historical spellings. Search with phonetic variations, Soundex equivalents, and common misspellings.",
                        rationale="Historical records often contain spelling variations that can hide relevant results.",
                        suggested_search_terms=json.dumps([person.surname, full_name]),
                        priority=0,
                    )
                    db.add(suggestion)
                    suggestions.append(suggestion)

            # Suggest immigration records for foreign-born
            if person.birth_place and person.nationality:
                title = f"Search immigration records for {full_name}"
                if title not in existing_titles:
                    suggestion = ResearchGuidanceSuggestion(
                        project_id=project_id,
                        person_id=person.id,
                        suggestion_type=ResearchGuidanceType.DATABASE_SUGGESTION,
                        title=title,
                        description=f"Search passenger lists and naturalization records for {full_name} from {person.birth_place}.",
                        rationale="Immigration records can provide family connections and origin details.",
                        suggested_database=ExternalDatabaseSource.ANCESTRY,
                        suggested_record_type="immigration",
                        suggested_location=person.birth_place,
                        priority=1,
                    )
                    db.add(suggestion)
                    suggestions.append(suggestion)

        if suggestions:
            await db.commit()

        return suggestions

    @staticmethod
    async def get_active_suggestions(
        db: AsyncSession,
        project_id: int,
        person_id: Optional[int] = None,
        skip: int = 0,
        limit: int = 20,
    ) -> List[ResearchGuidanceSuggestion]:
        query = select(ResearchGuidanceSuggestion).where(
            and_(
                ResearchGuidanceSuggestion.project_id == project_id,
                ResearchGuidanceSuggestion.is_dismissed == False,
                ResearchGuidanceSuggestion.is_completed == False,
            )
        )

        if person_id:
            query = query.where(ResearchGuidanceSuggestion.person_id == person_id)

        query = (
            query.order_by(
                desc(ResearchGuidanceSuggestion.priority),
                desc(ResearchGuidanceSuggestion.created_at),
            )
            .offset(skip)
            .limit(limit)
        )

        result = await db.execute(query)
        return list(result.scalars().all())

    # ========================================================================
    # DNA MATCHING
    # ========================================================================

    @staticmethod
    async def create_dna_profile(
        db: AsyncSession,
        project_id: int,
        created_by: int,
        **profile_data: Any,
    ) -> DNAProfile:
        profile = DNAProfile(project_id=project_id, created_by=created_by, **profile_data)
        db.add(profile)
        await db.commit()
        await db.refresh(profile)
        return profile

    @staticmethod
    async def create_dna_match(db: AsyncSession, **match_data: Any) -> DNAMatch:
        match = DNAMatch(**match_data)
        db.add(match)
        await db.commit()
        await db.refresh(match)
        return match

    @staticmethod
    async def get_dna_matches(db: AsyncSession, profile_id: int) -> List[DNAMatch]:
        result = await db.execute(
            select(DNAMatch)
            .where(
                or_(
                    DNAMatch.profile1_id == profile_id,
                    DNAMatch.profile2_id == profile_id,
                )
            )
            .order_by(desc(DNAMatch.shared_centimorgans))
        )
        return list(result.scalars().all())

    # ========================================================================
    # EXTERNAL REFERENCES
    # ========================================================================

    @staticmethod
    async def create_external_reference(
        db: AsyncSession,
        project_id: int,
        created_by: int,
        **ref_data: Any,
    ) -> ExternalRecordReference:
        ref = ExternalRecordReference(project_id=project_id, created_by=created_by, **ref_data)
        db.add(ref)
        await db.commit()
        await db.refresh(ref)
        return ref

    @staticmethod
    async def get_person_external_references(
        db: AsyncSession, person_id: int
    ) -> List[ExternalRecordReference]:
        result = await db.execute(
            select(ExternalRecordReference).where(ExternalRecordReference.person_id == person_id)
        )
        return list(result.scalars().all())
