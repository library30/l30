# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Strategic plan analytics, dashboard, and board report."""

from datetime import timezone
from typing import Any, Dict, List
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from ..core.error_codes import ErrorCode
from ..core.exceptions import ResourceNotFoundError
from ..core.datetime_utils import utc_now
from ..models.strategic import (
    GoalStatus,
    PlanStatus,
    StrategicPlan,
)


# ---------------------------------------------------------------------------
# Analytics / Dashboard / Board Report
# ---------------------------------------------------------------------------


def _compute_status_breakdown(goals) -> Dict[str, int]:
    return {
        "not_started": sum(1 for g in goals if g.status == GoalStatus.NOT_STARTED),
        "on_track": sum(1 for g in goals if g.status == GoalStatus.ON_TRACK),
        "at_risk": sum(1 for g in goals if g.status == GoalStatus.AT_RISK),
        "delayed": sum(1 for g in goals if g.status == GoalStatus.DELAYED),
        "completed": sum(1 for g in goals if g.status == GoalStatus.COMPLETED),
    }


def _compute_goals_by_department(goals) -> List[Dict[str, Any]]:
    dept_map: Dict[str, Dict[str, int]] = {}
    for g in goals:
        dept = g.department or "Unassigned"
        if dept not in dept_map:
            dept_map[dept] = {"count": 0, "progress_sum": 0}
        dept_map[dept]["count"] += 1
        dept_map[dept]["progress_sum"] += g.progress
    return [
        {
            "department": dept,
            "count": data["count"],
            "progress": data["progress_sum"] // data["count"] if data["count"] > 0 else 0,
        }
        for dept, data in dept_map.items()
    ]


def _compute_goals_by_category(goals) -> List[Dict[str, Any]]:
    cat_map: Dict[str, Dict[str, int]] = {}
    for g in goals:
        cat = g.category or "Uncategorized"
        if cat not in cat_map:
            cat_map[cat] = {"count": 0, "progress_sum": 0}
        cat_map[cat]["count"] += 1
        cat_map[cat]["progress_sum"] += g.progress
    return [
        {
            "category": cat,
            "count": data["count"],
            "progress": data["progress_sum"] // data["count"] if data["count"] > 0 else 0,
        }
        for cat, data in cat_map.items()
    ]


def _compute_at_risk_goals(goals, now) -> List[Dict[str, Any]]:
    at_risk: List[Dict[str, Any]] = []
    for g in goals:
        if g.status == GoalStatus.AT_RISK:
            at_risk.append(
                {
                    "id": g.id,
                    "title": g.title,
                    "status": g.status.value,
                    "progress": g.progress,
                    "target_date": g.target_date,
                    "reason": "Marked as at-risk",
                }
            )
        elif g.status == GoalStatus.DELAYED:
            at_risk.append(
                {
                    "id": g.id,
                    "title": g.title,
                    "status": g.status.value,
                    "progress": g.progress,
                    "target_date": g.target_date,
                    "reason": "Goal is delayed",
                }
            )
        elif g.target_date and g.status != GoalStatus.COMPLETED:
            days_remaining = (
                (
                    g.target_date
                    if g.target_date.tzinfo
                    else g.target_date.replace(tzinfo=timezone.utc)
                )
                - now
            ).days
            if days_remaining < 0:
                at_risk.append(
                    {
                        "id": g.id,
                        "title": g.title,
                        "status": g.status.value,
                        "progress": g.progress,
                        "target_date": g.target_date,
                        "reason": f"Overdue by {abs(days_remaining)} days",
                    }
                )
    return at_risk


async def get_dashboard(db: AsyncSession) -> dict:
    result = await db.execute(
        select(StrategicPlan)
        .where(StrategicPlan.status == PlanStatus.ACTIVE)
        .options(selectinload(StrategicPlan.goals))
        .limit(1)
    )
    plan = result.scalar_one_or_none()

    if not plan:
        return {"has_active_plan": False, "message": "No active strategic plan"}

    goals = plan.goals
    total_goals = len(goals)

    completed = sum(1 for g in goals if g.status == GoalStatus.COMPLETED)
    on_track = sum(1 for g in goals if g.status == GoalStatus.ON_TRACK)
    at_risk = sum(1 for g in goals if g.status == GoalStatus.AT_RISK)
    delayed = sum(1 for g in goals if g.status == GoalStatus.DELAYED)
    overall_progress = sum(g.progress for g in goals) // total_goals if total_goals > 0 else 0

    categories: Dict[str, Dict[str, int]] = {}
    for g in goals:
        cat = g.category or "Uncategorized"
        if cat not in categories:
            categories[cat] = {"count": 0, "progress": 0}
        categories[cat]["count"] += 1
        categories[cat]["progress"] += g.progress
    for cat in categories:
        categories[cat]["progress"] = categories[cat]["progress"] // categories[cat]["count"]

    return {
        "has_active_plan": True,
        "plan": {
            "id": plan.id,
            "title": plan.title,
            "period": f"{plan.period_start.year}-{plan.period_end.year}",
            "mission": plan.mission,
            "vision": plan.vision,
            "values": plan.values or [],
        },
        "progress": {
            "overall": overall_progress,
            "total_goals": total_goals,
            "completed": completed,
            "on_track": on_track,
            "at_risk": at_risk,
            "delayed": delayed,
            "not_started": total_goals - completed - on_track - at_risk - delayed,
        },
        "by_category": categories,
        "next_review": plan.next_review.isoformat() if plan.next_review else None,
    }


async def get_our_story(db: AsyncSession) -> dict:
    result = await db.execute(
        select(StrategicPlan)
        .where(StrategicPlan.status == "active")
        .options(
            selectinload(StrategicPlan.goals),
            selectinload(StrategicPlan.milestones),
        )
        .limit(1)
    )
    plan = result.scalar_one_or_none()

    if not plan:
        return {"has_plan": False}

    public_goals = [
        {
            "id": g.id,
            "title": g.title,
            "description": g.public_description or g.description,
            "category": g.category,
            "progress": g.progress,
            "status": g.status,
        }
        for g in plan.goals
        if g.is_public
    ]

    public_milestones = [
        {
            "id": m.id,
            "title": m.title,
            "celebration_text": m.celebration_text,
            "impact_story": m.impact_story,
            "photo_url": m.photo_url,
            "achieved_date": m.achieved_date,
            "milestone_type": m.milestone_type,
        }
        for m in plan.milestones
        if m.is_public
    ]

    history = []
    if plan.history_timeline:
        for event in plan.history_timeline:
            history.append(
                {
                    "year": event.get("year", 0),
                    "title": event.get("title", ""),
                    "description": event.get("description"),
                    "image_url": event.get("image_url"),
                }
            )

    return {
        "has_plan": True,
        "mission": plan.mission,
        "vision": plan.vision,
        "values": plan.values or [],
        "story_intro": plan.story_intro,
        "hero_image_url": plan.hero_image_url,
        "history_timeline": history,
        "goals": public_goals,
        "milestones": public_milestones,
        "plan_period": f"{plan.period_start.year}-{plan.period_end.year}",
    }


async def get_analytics(db: AsyncSession) -> dict:
    result = await db.execute(
        select(StrategicPlan)
        .where(StrategicPlan.status == PlanStatus.ACTIVE)
        .options(selectinload(StrategicPlan.goals))
        .limit(1)
    )
    plan = result.scalar_one_or_none()

    if not plan:
        return {
            "overall_progress": 0,
            "goals_by_status": {
                "not_started": 0,
                "on_track": 0,
                "at_risk": 0,
                "delayed": 0,
                "completed": 0,
            },
            "goals_by_department": [],
            "goals_by_category": [],
            "recent_progress_updates": [],
            "upcoming_deadlines": [],
            "at_risk_goals": [],
            "total_goals": 0,
            "plan_period": None,
        }

    goals = plan.goals
    total_goals = len(goals)
    overall_progress = sum(g.progress for g in goals) // total_goals if total_goals > 0 else 0

    status_breakdown = _compute_status_breakdown(goals)
    goals_by_department = _compute_goals_by_department(goals)
    goals_by_category = _compute_goals_by_category(goals)

    # Recent progress updates
    recent_updates = []
    for g in goals:
        if g.updates:
            for update in g.updates[-3:]:
                recent_updates.append(
                    {
                        "goal_id": g.id,
                        "goal_title": g.title,
                        "progress": update.get("progress", 0),
                        "note": update.get("note"),
                        "updated_at": update.get("date", ""),
                        "updated_by": update.get("updated_by"),
                    }
                )
    recent_updates.sort(key=lambda x: x["updated_at"], reverse=True)
    recent_updates = recent_updates[:10]

    # Upcoming deadlines
    now = utc_now()
    upcoming_deadlines = []
    for g in goals:
        if g.target_date and g.status != GoalStatus.COMPLETED:
            days_remaining = (
                (
                    g.target_date
                    if g.target_date.tzinfo
                    else g.target_date.replace(tzinfo=timezone.utc)
                )
                - now
            ).days
            if 0 <= days_remaining <= 30:
                upcoming_deadlines.append(
                    {
                        "goal_id": g.id,
                        "title": g.title,
                        "target_date": g.target_date,
                        "progress": g.progress,
                        "status": str(g.status),
                        "days_remaining": days_remaining,
                    }
                )
    upcoming_deadlines.sort(key=lambda x: x["days_remaining"])

    at_risk_goals = _compute_at_risk_goals(goals, now)

    return {
        "overall_progress": overall_progress,
        "goals_by_status": status_breakdown,
        "goals_by_department": goals_by_department,
        "goals_by_category": goals_by_category,
        "recent_progress_updates": recent_updates,
        "upcoming_deadlines": upcoming_deadlines,
        "at_risk_goals": at_risk_goals,
        "total_goals": total_goals,
        "plan_period": f"{plan.period_start.year}-{plan.period_end.year}",
    }


async def get_board_report(plan_id: int, db: AsyncSession) -> dict:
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

    goals = plan.goals
    total_goals = len(goals)
    overall_progress = sum(g.progress for g in goals) // total_goals if total_goals > 0 else 0

    status_summary = _compute_status_breakdown(goals)

    # Goals by category (dict form for the report)
    goals_by_cat: Dict[str, Dict[str, int]] = {}
    for g in goals:
        cat = g.category or "Uncategorized"
        if cat not in goals_by_cat:
            goals_by_cat[cat] = {"count": 0, "progress": 0}
        goals_by_cat[cat]["count"] += 1
        goals_by_cat[cat]["progress"] += g.progress
    for cat in goals_by_cat:
        goals_by_cat[cat]["progress"] = (
            goals_by_cat[cat]["progress"] // goals_by_cat[cat]["count"]
            if goals_by_cat[cat]["count"] > 0
            else 0
        )

    report_goals = [
        {
            "id": g.id,
            "title": g.title,
            "description": g.description,
            "category": g.category,
            "department": g.department,
            "progress": g.progress,
            "status": str(g.status),
            "target_date": g.target_date,
            "owner": g.owner,
            "recent_updates": g.updates[-3:] if g.updates else [],
        }
        for g in goals
    ]

    report_milestones = [
        {
            "id": m.id,
            "title": m.title,
            "description": m.description,
            "achieved_date": m.achieved_date.isoformat() if m.achieved_date else None,
            "celebration_text": m.celebration_text,
            "milestone_type": m.milestone_type,
        }
        for m in plan.milestones
        if m.achieved_date
    ]

    key_achievements = []
    for g in goals:
        if g.status == GoalStatus.COMPLETED:
            key_achievements.append(f"Completed: {g.title}")
    for m in plan.milestones:
        if m.achieved_date:
            key_achievements.append(f"Milestone: {m.title}")

    areas_of_concern = []
    now = utc_now()
    for g in goals:
        if g.status == GoalStatus.AT_RISK:
            areas_of_concern.append(f"At Risk: {g.title} - {g.progress}% complete")
        elif g.status == GoalStatus.DELAYED:
            areas_of_concern.append(f"Delayed: {g.title} - {g.progress}% complete")
        elif g.target_date and g.status != GoalStatus.COMPLETED:
            days_remaining = (
                (
                    g.target_date
                    if g.target_date.tzinfo
                    else g.target_date.replace(tzinfo=timezone.utc)
                )
                - now
            ).days
            if days_remaining < 0:
                areas_of_concern.append(
                    f"Overdue: {g.title} - {g.progress}% complete, {abs(days_remaining)} days overdue"
                )

    return {
        "generated_at": utc_now(),
        "plan_id": plan.id,
        "plan_title": plan.title,
        "plan_period": f"{plan.period_start.year}-{plan.period_end.year}",
        "mission": plan.mission,
        "vision": plan.vision,
        "overall_progress": overall_progress,
        "status_summary": status_summary,
        "goals_by_category": goals_by_cat,
        "goals": report_goals,
        "milestones": report_milestones,
        "key_achievements": key_achievements,
        "areas_of_concern": areas_of_concern,
    }
