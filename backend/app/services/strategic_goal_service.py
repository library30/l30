# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Strategic goal and milestone operations."""

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from ..core.error_codes import ErrorCode
from ..core.exceptions import ResourceNotFoundError, ValidationError
from ..core.datetime_utils import utc_now
from ..models.strategic import (
    GoalStatus,
    StrategicGoal,
    StrategicMilestone,
    StrategicPlan,
)


# ---------------------------------------------------------------------------
# Goal operations
# ---------------------------------------------------------------------------


async def create_goal(goal_data: dict, plan_id: int, db: AsyncSession) -> StrategicGoal:
    plan_result = await db.execute(select(StrategicPlan).where(StrategicPlan.id == plan_id))
    if not plan_result.scalar_one_or_none():
        raise ResourceNotFoundError(
            code=ErrorCode.RESOURCE_NOT_FOUND,
            message="Plan not found",
        )

    goal = StrategicGoal(plan_id=plan_id, **goal_data)
    db.add(goal)
    await db.commit()
    await db.refresh(goal)
    return goal


async def list_goals(
    db: AsyncSession,
    plan_id: int,
    *,
    page: int = 1,
    per_page: int = 20,
    goal_status: Optional[str] = None,
    category: Optional[str] = None,
) -> Dict[str, Any]:
    plan_result = await db.execute(select(StrategicPlan).where(StrategicPlan.id == plan_id))
    if not plan_result.scalar_one_or_none():
        raise ResourceNotFoundError(
            code=ErrorCode.RESOURCE_NOT_FOUND,
            message="Plan not found",
        )

    query = select(StrategicGoal).where(StrategicGoal.plan_id == plan_id)
    count_query = select(func.count(StrategicGoal.id)).where(StrategicGoal.plan_id == plan_id)

    if goal_status:
        query = query.where(StrategicGoal.status == goal_status)
        count_query = count_query.where(StrategicGoal.status == goal_status)
    if category:
        query = query.where(StrategicGoal.category == category)
        count_query = count_query.where(StrategicGoal.category == category)

    total_result = await db.execute(count_query)
    total = total_result.scalar() or 0

    offset = (page - 1) * per_page
    query = (
        query.order_by(StrategicGoal.display_order, StrategicGoal.created_at)
        .offset(offset)
        .limit(per_page)
    )
    result = await db.execute(query)
    goals = result.scalars().all()

    return {"goals": goals, "total": total}


async def get_goal_by_id(db: AsyncSession, goal_id: int) -> StrategicGoal:
    result = await db.execute(select(StrategicGoal).where(StrategicGoal.id == goal_id))
    goal = result.scalar_one_or_none()
    if not goal:
        raise ResourceNotFoundError(
            code=ErrorCode.RESOURCE_NOT_FOUND,
            message="Goal not found",
        )
    return goal


_UPDATABLE_GOAL_FIELDS = {
    "title",
    "description",
    "category",
    "target_date",
    "progress",
    "status",
    "metrics",
    "owner",
    "priority",
}


async def update_goal(goal_id: int, goal_data: dict, db: AsyncSession) -> StrategicGoal:
    goal = await get_goal_by_id(db, goal_id)

    new_status = goal_data.get("status")
    for key, value in goal_data.items():
        if key in _UPDATABLE_GOAL_FIELDS:
            setattr(goal, key, value)

    goal.updated_at = datetime.now(timezone.utc)

    if new_status == "completed" and not goal.completed_date:
        goal.completed_date = datetime.now(timezone.utc)
        goal.progress = 100

    await db.commit()
    await db.refresh(goal)
    return goal


async def record_goal_progress(
    goal_id: int,
    progress: int,
    note: Optional[str],
    status: Optional[str],
    user_email: str,
    db: AsyncSession,
) -> StrategicGoal:
    goal = await get_goal_by_id(db, goal_id)

    goal.progress = progress

    if status:
        goal.status = status

    if progress >= 100:
        goal.status = GoalStatus.COMPLETED
        goal.completed_date = datetime.now(timezone.utc)

    updates = goal.updates or []
    updates.append(
        {
            "date": datetime.now(timezone.utc).isoformat(),
            "progress": progress,
            "note": note,
            "updated_by": user_email,
        }
    )
    goal.updates = updates
    goal.updated_at = datetime.now(timezone.utc)

    await db.commit()
    await db.refresh(goal)
    return goal


async def get_goal_progress(goal_id: int, db: AsyncSession) -> dict:
    goal = await get_goal_by_id(db, goal_id)

    milestones_result = await db.execute(
        select(StrategicMilestone)
        .where(StrategicMilestone.goal_id == goal_id)
        .order_by(StrategicMilestone.achieved_date)
    )
    milestones = milestones_result.scalars().all()

    achieved_milestones = sum(1 for m in milestones if m.achieved_date is not None)
    total_milestones = len(milestones)
    milestone_progress = (
        (achieved_milestones / total_milestones * 100) if total_milestones > 0 else 0
    )

    return {
        "goal_id": goal.id,
        "title": goal.title,
        "overall_progress": goal.progress,
        "status": goal.status,
        "target_date": goal.target_date,
        "completed_date": goal.completed_date,
        "milestones": {
            "total": total_milestones,
            "completed": achieved_milestones,
            "progress_percent": int(milestone_progress),
        },
        "metrics": goal.metrics or [],
        "updates": goal.updates or [],
    }


async def delete_goal(goal_id: int, db: AsyncSession) -> None:
    goal = await get_goal_by_id(db, goal_id)
    await db.delete(goal)
    await db.commit()


async def reorder_goals(plan_id: int, goal_ids: List[int], db: AsyncSession) -> None:
    # Verify plan exists
    result = await db.execute(select(StrategicPlan).where(StrategicPlan.id == plan_id))
    if not result.scalar_one_or_none():
        raise ResourceNotFoundError(
            code=ErrorCode.RESOURCE_NOT_FOUND,
            message="Plan not found",
        )

    for index, gid in enumerate(goal_ids):
        result = await db.execute(
            select(StrategicGoal).where(StrategicGoal.id == gid, StrategicGoal.plan_id == plan_id)
        )
        goal = result.scalar_one_or_none()
        if goal:
            goal.display_order = index
            goal.updated_at = utc_now()

    await db.commit()


async def get_staff_goals(db: AsyncSession) -> dict:
    result = await db.execute(
        select(StrategicPlan)
        .where(StrategicPlan.status == "active")
        .options(selectinload(StrategicPlan.goals))
        .limit(1)
    )
    plan = result.scalar_one_or_none()

    if not plan:
        return {"has_plan": False, "goals": []}

    staff_goals = [
        {
            "id": g.id,
            "title": g.title,
            "description": g.description,
            "category": g.category,
            "department": g.department,
            "progress": g.progress,
            "status": g.status,
            "can_update": g.staff_can_update,
            "target_date": g.target_date.isoformat() if g.target_date else None,
            "metrics": g.metrics,
        }
        for g in plan.goals
        if g.staff_can_update or g.department
    ]

    return {
        "has_plan": True,
        "plan_title": plan.title,
        "mission": plan.mission,
        "goals": staff_goals,
    }


async def update_goal_progress(goal_id: int, progress: int, db: AsyncSession) -> StrategicGoal:
    if not (0 <= progress <= 100):
        raise ValidationError(
            code=ErrorCode.INVALID_PARAMETER,
            message="Progress must be between 0 and 100",
        )

    goal = await get_goal_by_id(db, goal_id)
    goal.progress = progress
    goal.updated_at = datetime.now(timezone.utc)

    if progress == 100 and goal.status != GoalStatus.COMPLETED:
        goal.status = GoalStatus.COMPLETED
        goal.completed_date = datetime.now(timezone.utc)

    await db.commit()
    await db.refresh(goal)
    return goal


async def update_goal_status(goal_id: int, status: str, db: AsyncSession) -> StrategicGoal:
    goal = await get_goal_by_id(db, goal_id)
    if isinstance(status, str):
        status = GoalStatus(status)
    goal.status = status
    goal.updated_at = datetime.now(timezone.utc)

    if status == GoalStatus.COMPLETED and not goal.completed_date:
        goal.completed_date = datetime.now(timezone.utc)

    await db.commit()
    await db.refresh(goal)
    return goal


# ---------------------------------------------------------------------------
# Milestone operations
# ---------------------------------------------------------------------------


async def list_milestones(
    db: AsyncSession,
    plan_id: int,
    *,
    page: int = 1,
    per_page: int = 20,
    include_private: bool = False,
    is_staff: bool = False,
) -> Dict[str, Any]:
    query = select(StrategicMilestone).where(StrategicMilestone.plan_id == plan_id)
    count_query = select(func.count(StrategicMilestone.id)).where(
        StrategicMilestone.plan_id == plan_id
    )

    if not include_private or not is_staff:
        query = query.where(StrategicMilestone.is_public == True)  # noqa: E712
        count_query = count_query.where(StrategicMilestone.is_public == True)  # noqa: E712

    total_result = await db.execute(count_query)
    total = total_result.scalar() or 0

    offset = (page - 1) * per_page
    query = (
        query.order_by(
            StrategicMilestone.display_order,
            StrategicMilestone.achieved_date.desc(),
        )
        .offset(offset)
        .limit(per_page)
    )
    result = await db.execute(query)
    milestones = result.scalars().all()

    return {"milestones": milestones, "total": total}


async def create_milestone(
    milestone_data: dict,
    plan_id: int,
    user_id: int,
    db: AsyncSession,
) -> StrategicMilestone:
    plan_result = await db.execute(select(StrategicPlan).where(StrategicPlan.id == plan_id))
    if not plan_result.scalar_one_or_none():
        raise ResourceNotFoundError(
            code=ErrorCode.RESOURCE_NOT_FOUND,
            message="Plan not found",
        )

    milestone = StrategicMilestone(plan_id=plan_id, created_by_id=user_id, **milestone_data)
    db.add(milestone)
    await db.commit()
    await db.refresh(milestone)
    return milestone


async def update_milestone(
    milestone_id: int, milestone_data: dict, db: AsyncSession
) -> StrategicMilestone:
    result = await db.execute(
        select(StrategicMilestone).where(StrategicMilestone.id == milestone_id)
    )
    milestone = result.scalar_one_or_none()
    if not milestone:
        raise ResourceNotFoundError(
            code=ErrorCode.RESOURCE_NOT_FOUND,
            message="Milestone not found",
        )

    for key, value in milestone_data.items():
        setattr(milestone, key, value)
    milestone.updated_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(milestone)
    return milestone


async def delete_milestone(milestone_id: int, db: AsyncSession) -> None:
    result = await db.execute(
        select(StrategicMilestone).where(StrategicMilestone.id == milestone_id)
    )
    milestone = result.scalar_one_or_none()
    if not milestone:
        raise ResourceNotFoundError(
            code=ErrorCode.RESOURCE_NOT_FOUND,
            message="Milestone not found",
        )
    await db.delete(milestone)
    await db.commit()
