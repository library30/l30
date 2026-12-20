# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Strategic goal template operations."""

from typing import List, Optional
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from ..core.error_codes import ErrorCode
from ..core.exceptions import ResourceNotFoundError
from ..models.strategic import (
    StrategicGoalTemplate,
)


# ---------------------------------------------------------------------------
# Template operations
# ---------------------------------------------------------------------------


async def list_templates(
    db: AsyncSession, *, category: Optional[str] = None
) -> List[StrategicGoalTemplate]:
    query = select(StrategicGoalTemplate)
    if category:
        query = query.where(StrategicGoalTemplate.category == category)
    query = query.order_by(StrategicGoalTemplate.name)
    result = await db.execute(query)
    return list(result.scalars().all())


async def get_template_by_id(db: AsyncSession, template_id: int) -> StrategicGoalTemplate:
    result = await db.execute(
        select(StrategicGoalTemplate).where(StrategicGoalTemplate.id == template_id)
    )
    template = result.scalar_one_or_none()
    if not template:
        raise ResourceNotFoundError(
            code=ErrorCode.RESOURCE_NOT_FOUND,
            message="Template not found",
        )
    return template


async def create_template(template_data: dict, db: AsyncSession) -> StrategicGoalTemplate:
    template = StrategicGoalTemplate(**template_data)
    db.add(template)
    await db.commit()
    await db.refresh(template)
    return template


async def update_template(
    template_id: int, template_data: dict, db: AsyncSession
) -> StrategicGoalTemplate:
    template = await get_template_by_id(db, template_id)
    for key, value in template_data.items():
        setattr(template, key, value)
    await db.commit()
    await db.refresh(template)
    return template


async def delete_template(template_id: int, db: AsyncSession) -> None:
    template = await get_template_by_id(db, template_id)
    await db.delete(template)
    await db.commit()


async def seed_default_templates(db: AsyncSession) -> dict:
    default_templates = [
        {
            "name": "Increase Library Card Registration",
            "description": "A goal focused on growing the number of library card holders in the community through outreach, partnerships, and promotional campaigns.",
            "category": "Community",
            "suggested_timeline_months": 12,
            "default_metrics": [
                {"name": "New registrations", "unit": "cards", "target_placeholder": "1000"},
                {"name": "Outreach events held", "unit": "events", "target_placeholder": "12"},
                {"name": "Partner organizations", "unit": "partners", "target_placeholder": "5"},
            ],
            "is_system_template": True,
        },
        {
            "name": "Expand Digital Collection",
            "description": "Enhance the library's digital offerings including e-books, audiobooks, streaming services, and online databases to meet patron demand.",
            "category": "Technology",
            "suggested_timeline_months": 18,
            "default_metrics": [
                {"name": "Digital titles added", "unit": "titles", "target_placeholder": "5000"},
                {"name": "Digital circulation increase", "unit": "%", "target_placeholder": "25"},
                {"name": "New digital services", "unit": "services", "target_placeholder": "3"},
            ],
            "is_system_template": True,
        },
        {
            "name": "Launch New Program",
            "description": "Develop and launch a new library program to serve community needs, including planning, piloting, and full implementation.",
            "category": "Programming",
            "suggested_timeline_months": 6,
            "default_metrics": [
                {"name": "Program sessions held", "unit": "sessions", "target_placeholder": "24"},
                {"name": "Participants reached", "unit": "people", "target_placeholder": "200"},
                {"name": "Satisfaction rating", "unit": "%", "target_placeholder": "90"},
            ],
            "is_system_template": True,
        },
        {
            "name": "Improve Facility",
            "description": "Upgrade library facilities to better serve patrons, including renovations, accessibility improvements, and new amenities.",
            "category": "Facilities",
            "suggested_timeline_months": 24,
            "default_metrics": [
                {"name": "Square footage improved", "unit": "sq ft", "target_placeholder": "1000"},
                {"name": "ADA compliance items", "unit": "items", "target_placeholder": "10"},
                {"name": "Patron satisfaction", "unit": "%", "target_placeholder": "85"},
            ],
            "is_system_template": True,
        },
        {
            "name": "Staff Training Initiative",
            "description": "Comprehensive staff development program to enhance skills, knowledge, and service quality across all departments.",
            "category": "Staff Development",
            "suggested_timeline_months": 12,
            "default_metrics": [
                {"name": "Training hours per staff", "unit": "hours", "target_placeholder": "40"},
                {"name": "Staff completing program", "unit": "%", "target_placeholder": "100"},
                {
                    "name": "New certifications earned",
                    "unit": "certifications",
                    "target_placeholder": "15",
                },
            ],
            "is_system_template": True,
        },
    ]

    created_count = 0
    for tpl_data in default_templates:
        result = await db.execute(
            select(StrategicGoalTemplate).where(StrategicGoalTemplate.name == tpl_data["name"])
        )
        if not result.scalar_one_or_none():
            db.add(StrategicGoalTemplate(**tpl_data))
            created_count += 1

    await db.commit()
    return {
        "message": f"Seeded {created_count} default templates",
        "total_templates": len(default_templates),
        "created": created_count,
        "skipped": len(default_templates) - created_count,
    }
