# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Strategic plan operations."""

from datetime import datetime, timezone
from typing import Any, Dict, Optional
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from ..core.error_codes import ErrorCode
from ..core.exceptions import ResourceNotFoundError, ValidationError
from ..models.strategic import (
    PlanStatus,
    StrategicGoal,
    StrategicMilestone,
    StrategicPlan,
)


# ---------------------------------------------------------------------------
# Plan operations
# ---------------------------------------------------------------------------


async def get_active_plan(db: AsyncSession) -> Optional[StrategicPlan]:
    result = await db.execute(
        select(StrategicPlan)
        .where(StrategicPlan.status == PlanStatus.ACTIVE)
        .options(selectinload(StrategicPlan.goals))
        .order_by(StrategicPlan.period_start.desc())
        .limit(1)
    )
    return result.scalar_one_or_none()


async def list_plans(
    db: AsyncSession,
    *,
    is_staff: bool = False,
    plan_status: Optional[str] = None,
    page: int = 1,
    per_page: int = 20,
) -> Dict[str, Any]:
    query = select(StrategicPlan).options(selectinload(StrategicPlan.goals))
    count_query = select(func.count(StrategicPlan.id))

    if not is_staff:
        query = query.where(StrategicPlan.status == PlanStatus.ACTIVE)
        count_query = count_query.where(StrategicPlan.status == PlanStatus.ACTIVE)
    elif plan_status:
        query = query.where(StrategicPlan.status == plan_status)
        count_query = count_query.where(StrategicPlan.status == plan_status)

    total_result = await db.execute(count_query)
    total = total_result.scalar() or 0

    offset = (page - 1) * per_page
    query = query.order_by(StrategicPlan.period_start.desc()).offset(offset).limit(per_page)
    result = await db.execute(query)
    plans = result.scalars().all()

    return {"plans": plans, "total": total}


async def get_plan_by_id(db: AsyncSession, plan_id: int) -> StrategicPlan:
    result = await db.execute(
        select(StrategicPlan)
        .where(StrategicPlan.id == plan_id)
        .options(selectinload(StrategicPlan.goals))
    )
    plan = result.scalar_one_or_none()
    if not plan:
        raise ResourceNotFoundError(
            code=ErrorCode.RESOURCE_NOT_FOUND,
            message="Plan not found",
        )
    return plan


async def create_plan(plan_data: dict, db: AsyncSession) -> StrategicPlan:
    db_plan = StrategicPlan(**plan_data)
    db.add(db_plan)
    await db.commit()
    await db.refresh(db_plan)

    # Reload with goals relationship
    result = await db.execute(
        select(StrategicPlan)
        .where(StrategicPlan.id == db_plan.id)
        .options(selectinload(StrategicPlan.goals))
    )
    return result.scalar_one()


async def update_plan(plan_id: int, plan_data: dict, db: AsyncSession) -> StrategicPlan:
    result = await db.execute(select(StrategicPlan).where(StrategicPlan.id == plan_id))
    db_plan = result.scalar_one_or_none()
    if not db_plan:
        raise ResourceNotFoundError(
            code=ErrorCode.RESOURCE_NOT_FOUND,
            message="Strategic plan not found",
        )

    for key, value in plan_data.items():
        setattr(db_plan, key, value)
    db_plan.updated_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(db_plan)

    # Reload with goals relationship
    result = await db.execute(
        select(StrategicPlan)
        .where(StrategicPlan.id == db_plan.id)
        .options(selectinload(StrategicPlan.goals))
    )
    return result.scalar_one()


async def activate_plan(plan_id: int, db: AsyncSession) -> str:
    # Deactivate current active plans
    result = await db.execute(
        select(StrategicPlan).where(StrategicPlan.status == PlanStatus.ACTIVE)
    )
    for active_plan in result.scalars().all():
        active_plan.status = PlanStatus.ARCHIVED

    # Activate the requested plan
    result = await db.execute(select(StrategicPlan).where(StrategicPlan.id == plan_id))
    plan = result.scalar_one_or_none()
    if not plan:
        raise ResourceNotFoundError(
            code=ErrorCode.RESOURCE_NOT_FOUND,
            message="Plan not found",
        )

    plan.status = PlanStatus.ACTIVE
    plan.updated_at = datetime.now(timezone.utc)
    await db.commit()
    return plan.title


async def delete_plan(plan_id: int, db: AsyncSession) -> None:
    result = await db.execute(select(StrategicPlan).where(StrategicPlan.id == plan_id))
    plan = result.scalar_one_or_none()
    if not plan:
        raise ResourceNotFoundError(
            code=ErrorCode.RESOURCE_NOT_FOUND,
            message="Plan not found",
        )
    if plan.status == PlanStatus.ACTIVE:
        raise ValidationError(
            code=ErrorCode.INVALID_PARAMETER,
            message="Cannot delete active plan. Archive it first.",
        )
    await db.delete(plan)
    await db.commit()


async def export_plan(plan_id: int, db: AsyncSession) -> dict:
    result = await db.execute(
        select(StrategicPlan)
        .where(StrategicPlan.id == plan_id)
        .options(
            selectinload(StrategicPlan.goals),
            selectinload(StrategicPlan.milestones),
        )
    )
    plan = result.scalar_one_or_none()
    if not plan:
        raise ResourceNotFoundError(
            code=ErrorCode.RESOURCE_NOT_FOUND,
            message="Plan not found",
        )

    return {
        "title": plan.title,
        "description": plan.description,
        "period_start": plan.period_start.isoformat() if plan.period_start else None,
        "period_end": plan.period_end.isoformat() if plan.period_end else None,
        "mission": plan.mission,
        "vision": plan.vision,
        "values": plan.values,
        "story_intro": plan.story_intro,
        "hero_image_url": plan.hero_image_url,
        "history_timeline": plan.history_timeline,
        "goals": [
            {
                "title": g.title,
                "description": g.description,
                "public_description": g.public_description,
                "category": g.category,
                "department": g.department,
                "target_date": g.target_date.isoformat() if g.target_date else None,
                "progress": g.progress,
                "status": g.status,
                "metrics": g.metrics,
                "priority": g.priority,
                "is_public": g.is_public,
                "staff_can_update": g.staff_can_update,
            }
            for g in plan.goals
        ],
        "milestones": [
            {
                "title": m.title,
                "description": m.description,
                "achieved_date": m.achieved_date.isoformat() if m.achieved_date else None,
                "celebration_text": m.celebration_text,
                "impact_story": m.impact_story,
                "photo_url": m.photo_url,
                "is_public": m.is_public,
                "is_featured": m.is_featured,
                "display_order": m.display_order,
                "milestone_type": m.milestone_type,
            }
            for m in plan.milestones
        ],
    }


async def import_plan(plan_data: dict, user_id: int, db: AsyncSession) -> Dict[str, Any]:
    from dateutil.parser import parse as parse_date

    plan = StrategicPlan(
        title=plan_data["title"],
        description=plan_data.get("description"),
        period_start=parse_date(plan_data["period_start"]),
        period_end=parse_date(plan_data["period_end"]),
        mission=plan_data.get("mission"),
        vision=plan_data.get("vision"),
        values=plan_data.get("values", []),
        story_intro=plan_data.get("story_intro"),
        hero_image_url=plan_data.get("hero_image_url"),
        history_timeline=plan_data.get("history_timeline", []),
        status="draft",
        created_by_id=user_id,
    )
    db.add(plan)
    await db.flush()

    goals_list = plan_data.get("goals") or []
    for goal_data in goals_list:
        goal = StrategicGoal(
            plan_id=plan.id,
            title=goal_data.get("title", "Untitled Goal"),
            description=goal_data.get("description"),
            public_description=goal_data.get("public_description"),
            category=goal_data.get("category"),
            department=goal_data.get("department"),
            target_date=(
                parse_date(goal_data["target_date"]) if goal_data.get("target_date") else None
            ),
            progress=goal_data.get("progress", 0),
            status=goal_data.get("status", "not_started"),
            metrics=goal_data.get("metrics", []),
            priority=goal_data.get("priority", 3),
            is_public=goal_data.get("is_public", True),
            staff_can_update=goal_data.get("staff_can_update", False),
        )
        db.add(goal)

    milestones_list = plan_data.get("milestones") or []
    for milestone_data in milestones_list:
        milestone = StrategicMilestone(
            plan_id=plan.id,
            title=milestone_data.get("title", "Untitled Milestone"),
            description=milestone_data.get("description"),
            achieved_date=(
                parse_date(milestone_data["achieved_date"])
                if milestone_data.get("achieved_date")
                else None
            ),
            celebration_text=milestone_data.get("celebration_text"),
            impact_story=milestone_data.get("impact_story"),
            photo_url=milestone_data.get("photo_url"),
            is_public=milestone_data.get("is_public", True),
            is_featured=milestone_data.get("is_featured", False),
            display_order=milestone_data.get("display_order", 0),
            milestone_type=milestone_data.get("milestone_type", "achievement"),
            created_by_id=user_id,
        )
        db.add(milestone)

    await db.commit()
    await db.refresh(plan)

    return {
        "message": "Plan imported successfully",
        "plan_id": plan.id,
        "goals_imported": len(goals_list),
        "milestones_imported": len(milestones_list),
    }


async def get_import_info() -> dict:
    return {
        "import_types": [
            {
                "type": "goals",
                "description": "Import strategic goals from templates",
                "available": True,
            },
            {
                "type": "milestones",
                "description": "Import milestones for existing goals",
                "available": True,
            },
            {
                "type": "templates",
                "description": "Import goal templates",
                "available": True,
            },
        ],
        "message": "Use POST /strategic/import to import data",
    }
