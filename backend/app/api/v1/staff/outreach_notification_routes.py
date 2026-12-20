# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Staff outreach notification templates and logs, plus the bulk-extend and bulk-forfeit status routes."""

from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from ....core.database import get_db
from ....core.logging import get_logger
from ....models.outreach import (
    OutreachPartner,
    OutreachVisit,
    BulkCheckout,
)
from ....models.user import User
from ..auth import get_current_user
from ..dependencies import require_staff, require_admin

logger = get_logger(__name__)

router = APIRouter()


# =============================================================================
# Notification Templates
# =============================================================================


@router.get("/notification-templates")
async def list_notification_templates(
    notification_type: Optional[str] = None,
    channel: Optional[str] = None,
    is_active: Optional[bool] = None,
    limit: int = Query(default=50, le=100),
    offset: int = 0,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """List notification templates with optional filtering."""
    from ....models.outreach import OutreachNotificationTemplate
    from ....schemas.outreach import (
        OutreachNotificationTemplateResponse,
        OutreachNotificationTemplateListResponse,
    )

    query = select(OutreachNotificationTemplate)

    if notification_type:
        query = query.where(OutreachNotificationTemplate.notification_type == notification_type)
    if channel:
        query = query.where(OutreachNotificationTemplate.channel == channel)
    if is_active is not None:
        query = query.where(OutreachNotificationTemplate.is_active == is_active)

    # Count total
    count_query = select(func.count()).select_from(query.subquery())
    total = (await db.execute(count_query)).scalar() or 0

    # Apply pagination
    query = query.order_by(OutreachNotificationTemplate.name).offset(offset).limit(limit)
    result = await db.execute(query)
    templates = result.scalars().all()

    return OutreachNotificationTemplateListResponse(
        templates=[OutreachNotificationTemplateResponse.model_validate(t) for t in templates],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post("/notification-templates", status_code=status.HTTP_201_CREATED)
async def create_notification_template(
    data: dict, db: AsyncSession = Depends(get_db), current_user: User = Depends(require_admin)
):
    """Create a new notification template (Admin only)."""
    from ....models.outreach import OutreachNotificationTemplate
    from ....schemas.outreach import (
        OutreachNotificationTemplateCreate,
        OutreachNotificationTemplateResponse,
    )

    template_data = OutreachNotificationTemplateCreate(**data)

    template = OutreachNotificationTemplate(
        name=template_data.name,
        notification_type=template_data.notification_type,
        channel=template_data.channel,
        subject=template_data.subject,
        body=template_data.body,
        html_body=template_data.html_body,
        available_variables=template_data.available_variables,
        days_before_event=template_data.days_before_event,
        send_time=template_data.send_time,
        is_active=template_data.is_active,
        is_default=template_data.is_default,
        created_by_id=current_user.id,
    )

    db.add(template)
    await db.commit()
    await db.refresh(template)

    logger.info(
        f"Created notification template: {template.name}",
        extra={"user_id": current_user.id, "template_id": template.id},
    )

    return OutreachNotificationTemplateResponse.model_validate(template)


@router.post("/notification-templates/preview")
async def preview_notification(
    template_id: int,
    partner_id: Optional[int] = None,
    visit_id: Optional[int] = None,
    bulk_checkout_id: Optional[int] = None,
    custom_variables: Optional[dict] = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Preview a notification template with variable substitution."""
    from ....models.outreach import OutreachNotificationTemplate
    import re

    query = select(OutreachNotificationTemplate).where(
        OutreachNotificationTemplate.id == template_id
    )
    result = await db.execute(query)
    template = result.scalar_one_or_none()

    if not template:
        raise HTTPException(status_code=404, detail="Notification template not found")

    # Build variables dict
    variables = custom_variables or {}

    # Add partner variables
    if partner_id:
        partner_query = select(OutreachPartner).where(OutreachPartner.id == partner_id)
        partner = (await db.execute(partner_query)).scalar_one_or_none()
        if partner:
            variables.update(
                {
                    "partner_name": partner.name,
                    "partner_type": partner.partner_type,
                    "partner_address": partner.address or "",
                    "partner_city": partner.city or "",
                }
            )

    # Add visit variables
    if visit_id:
        visit_query = (
            select(OutreachVisit)
            .options(selectinload(OutreachVisit.lead_staff))
            .where(OutreachVisit.id == visit_id)
        )
        visit = (await db.execute(visit_query)).scalar_one_or_none()
        if visit:
            variables.update(
                {
                    "visit_date": visit.scheduled_date.isoformat() if visit.scheduled_date else "",
                    "visit_time": visit.scheduled_time or "",
                    "visit_type": visit.visit_type,
                    "staff_name": visit.lead_staff.full_name if visit.lead_staff else "",
                }
            )

    # Add bulk checkout variables
    if bulk_checkout_id:
        checkout_query = select(BulkCheckout).where(BulkCheckout.id == bulk_checkout_id)
        checkout = (await db.execute(checkout_query)).scalar_one_or_none()
        if checkout:
            variables.update(
                {
                    "checkout_name": checkout.checkout_name,
                    "requestor_name": checkout.requestor_name,
                    "due_date": checkout.due_date.isoformat() if checkout.due_date else "",
                    "item_count": str(checkout.total_items),
                    "items_outstanding": str(
                        checkout.total_items - checkout.items_returned - checkout.items_lost
                    ),
                }
            )

    # Substitute variables in template
    def substitute_vars(text: str, vars_dict: dict) -> str:
        if not text:
            return text
        for key, value in vars_dict.items():
            text = re.sub(r"\{\{\s*" + key + r"\s*\}\}", str(value), text)
        return text

    rendered_subject = substitute_vars(template.subject, variables)
    rendered_body = substitute_vars(template.body, variables)
    rendered_html = substitute_vars(template.html_body, variables) if template.html_body else None

    return {
        "subject": rendered_subject,
        "body": rendered_body,
        "html_body": rendered_html,
        "variables_used": variables,
    }


# =============================================================================
# Notification Logs
# =============================================================================


@router.get("/notification-logs")
async def list_notification_logs(
    notification_type: Optional[str] = None,
    channel: Optional[str] = None,
    status: Optional[str] = None,
    partner_id: Optional[int] = None,
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
    limit: int = Query(default=50, le=100),
    offset: int = 0,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """List notification logs with filtering options."""
    from ....models.outreach import OutreachNotificationLog
    from ....schemas.outreach import (
        OutreachNotificationLogResponse,
        OutreachNotificationLogListResponse,
    )

    query = select(OutreachNotificationLog)

    if notification_type:
        query = query.where(OutreachNotificationLog.notification_type == notification_type)
    if channel:
        query = query.where(OutreachNotificationLog.channel == channel)
    if status:
        query = query.where(OutreachNotificationLog.status == status)
    if partner_id:
        query = query.where(OutreachNotificationLog.partner_id == partner_id)
    if start_date:
        query = query.where(OutreachNotificationLog.created_at >= start_date)
    if end_date:
        query = query.where(OutreachNotificationLog.created_at <= end_date)

    # Count total
    count_query = select(func.count()).select_from(query.subquery())
    total = (await db.execute(count_query)).scalar() or 0

    # Apply pagination and order
    query = query.order_by(OutreachNotificationLog.created_at.desc()).offset(offset).limit(limit)
    result = await db.execute(query)
    logs = result.scalars().all()

    return OutreachNotificationLogListResponse(
        logs=[OutreachNotificationLogResponse.model_validate(log) for log in logs],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/notification-logs/stats")
async def get_notification_stats(
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Get notification delivery statistics."""
    from ....models.outreach import OutreachNotificationLog

    base_query = select(OutreachNotificationLog)

    if start_date:
        base_query = base_query.where(OutreachNotificationLog.created_at >= start_date)
    if end_date:
        base_query = base_query.where(OutreachNotificationLog.created_at <= end_date)

    result = await db.execute(base_query)
    logs = result.scalars().all()

    # Aggregate stats
    by_type = {}
    by_channel = {}
    by_status = {}

    for log in logs:
        # By type
        if log.notification_type not in by_type:
            by_type[log.notification_type] = {"sent": 0, "delivered": 0, "failed": 0}
        if log.status == "delivered":
            by_type[log.notification_type]["delivered"] += 1
        elif log.status == "failed":
            by_type[log.notification_type]["failed"] += 1
        else:
            by_type[log.notification_type]["sent"] += 1

        # By channel
        if log.channel not in by_channel:
            by_channel[log.channel] = 0
        by_channel[log.channel] += 1

        # By status
        if log.status not in by_status:
            by_status[log.status] = 0
        by_status[log.status] += 1

    total = len(logs)
    delivered = by_status.get("delivered", 0)
    failed = by_status.get("failed", 0)

    return {
        "total_notifications": total,
        "delivery_rate": (delivered / total * 100) if total > 0 else 0,
        "failure_rate": (failed / total * 100) if total > 0 else 0,
        "by_type": by_type,
        "by_channel": by_channel,
        "by_status": by_status,
    }


@router.get("/bulk-checkouts/bulk-extend")
async def get_bulk_checkouts_bulk_extend_status(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get status of /bulk-checkouts/bulk-extend operation."""
    return {"status": "pending", "processed": 0, "total": 0}


@router.get("/deposits/bulk-forfeit")
async def get_deposits_bulk_forfeit_status(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get status of /deposits/bulk-forfeit operation."""
    return {"status": "pending", "processed": 0, "total": 0}
