# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Equipment maintenance and alert routes."""

import math
from typing import Optional

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from ...core.database import get_db
from ...core.pagination_config import PaginationDefaults
from ...models.user import User
from ...schemas.equipment import (
    AlertAcknowledge,
    AlertListResponse,
    AlertResolve,
    AlertResponse,
    EquipmentBriefResponse,
    MaintenanceComplete,
    MaintenanceCreate,
    MaintenanceListResponse,
    MaintenanceResponse,
)
from ...services import equipment_service

from .dependencies import require_staff

router = APIRouter()


# ============================================================================
# Equipment Maintenance Endpoints
# ============================================================================


@router.post(
    "/maintenance", response_model=MaintenanceResponse, status_code=status.HTTP_201_CREATED
)
async def schedule_maintenance(
    maintenance_in: MaintenanceCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Schedule equipment maintenance. Staff only."""
    maintenance = await equipment_service.schedule_maintenance(
        db=db,
        equipment_id=maintenance_in.equipment_id,
        maintenance_type=maintenance_in.maintenance_type,
        scheduled_date=maintenance_in.scheduled_date,
        description=maintenance_in.description,
        staff_id=current_user.id,
    )

    equipment = await equipment_service.get_equipment(db, maintenance.equipment_id)

    return MaintenanceResponse(
        id=maintenance.id,
        equipment_id=maintenance.equipment_id,
        maintenance_type=maintenance.maintenance_type,
        status=maintenance.status,
        description=maintenance.description,
        issues_found=maintenance.issues_found,
        work_performed=maintenance.work_performed,
        scheduled_date=maintenance.scheduled_date,
        started_at=maintenance.started_at,
        completed_at=maintenance.completed_at,
        condition_before=maintenance.condition_before,
        condition_after=maintenance.condition_after,
        parts_cost=maintenance.parts_cost,
        labor_cost=maintenance.labor_cost,
        total_cost=maintenance.total_cost,
        external_vendor=maintenance.external_vendor,
        vendor_invoice=maintenance.vendor_invoice,
        performed_by_id=maintenance.performed_by_id,
        requires_followup=maintenance.requires_followup,
        followup_notes=maintenance.followup_notes,
        followup_date=maintenance.followup_date,
        created_at=maintenance.created_at,
        updated_at=maintenance.updated_at,
        equipment_name=equipment.name if equipment else None,
        equipment_barcode=equipment.barcode if equipment else None,
    )


@router.post("/maintenance/{maintenance_id}/start", response_model=MaintenanceResponse)
async def start_maintenance(
    maintenance_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Start scheduled maintenance. Staff only."""
    maintenance = await equipment_service.start_maintenance(
        db=db,
        maintenance_id=maintenance_id,
        staff_id=current_user.id,
    )

    equipment = await equipment_service.get_equipment(db, maintenance.equipment_id)

    return MaintenanceResponse(
        id=maintenance.id,
        equipment_id=maintenance.equipment_id,
        maintenance_type=maintenance.maintenance_type,
        status=maintenance.status,
        description=maintenance.description,
        issues_found=maintenance.issues_found,
        work_performed=maintenance.work_performed,
        scheduled_date=maintenance.scheduled_date,
        started_at=maintenance.started_at,
        completed_at=maintenance.completed_at,
        condition_before=maintenance.condition_before,
        condition_after=maintenance.condition_after,
        parts_cost=maintenance.parts_cost,
        labor_cost=maintenance.labor_cost,
        total_cost=maintenance.total_cost,
        external_vendor=maintenance.external_vendor,
        vendor_invoice=maintenance.vendor_invoice,
        performed_by_id=maintenance.performed_by_id,
        requires_followup=maintenance.requires_followup,
        followup_notes=maintenance.followup_notes,
        followup_date=maintenance.followup_date,
        created_at=maintenance.created_at,
        updated_at=maintenance.updated_at,
        equipment_name=equipment.name if equipment else None,
        equipment_barcode=equipment.barcode if equipment else None,
    )


@router.post("/maintenance/{maintenance_id}/complete", response_model=MaintenanceResponse)
async def complete_maintenance(
    maintenance_id: int,
    complete_in: MaintenanceComplete,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Complete maintenance task. Staff only."""
    maintenance = await equipment_service.complete_maintenance(
        db=db,
        maintenance_id=maintenance_id,
        staff_id=current_user.id,
        work_performed=complete_in.work_performed,
        condition_after=complete_in.condition_after,
        issues_found=complete_in.issues_found,
        parts_cost=complete_in.parts_cost,
        labor_cost=complete_in.labor_cost,
        external_vendor=complete_in.external_vendor,
        vendor_invoice=complete_in.vendor_invoice,
        requires_followup=complete_in.requires_followup,
        followup_notes=complete_in.followup_notes,
        followup_date=complete_in.followup_date,
    )

    equipment = await equipment_service.get_equipment(db, maintenance.equipment_id)

    return MaintenanceResponse(
        id=maintenance.id,
        equipment_id=maintenance.equipment_id,
        maintenance_type=maintenance.maintenance_type,
        status=maintenance.status,
        description=maintenance.description,
        issues_found=maintenance.issues_found,
        work_performed=maintenance.work_performed,
        scheduled_date=maintenance.scheduled_date,
        started_at=maintenance.started_at,
        completed_at=maintenance.completed_at,
        condition_before=maintenance.condition_before,
        condition_after=maintenance.condition_after,
        parts_cost=maintenance.parts_cost,
        labor_cost=maintenance.labor_cost,
        total_cost=maintenance.total_cost,
        external_vendor=maintenance.external_vendor,
        vendor_invoice=maintenance.vendor_invoice,
        performed_by_id=maintenance.performed_by_id,
        requires_followup=maintenance.requires_followup,
        followup_notes=maintenance.followup_notes,
        followup_date=maintenance.followup_date,
        created_at=maintenance.created_at,
        updated_at=maintenance.updated_at,
        equipment_name=equipment.name if equipment else None,
        equipment_barcode=equipment.barcode if equipment else None,
    )


@router.get("/{equipment_id:int}/maintenance", response_model=MaintenanceListResponse)
async def get_equipment_maintenance_history(
    equipment_id: int,
    page: int = Query(1, ge=1),
    per_page: int = Query(
        PaginationDefaults.DEFAULT_PAGE_SIZE, ge=1, le=PaginationDefaults.MAX_PAGE_SIZE
    ),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Get maintenance history for equipment. Staff only."""
    records, total = await equipment_service.get_maintenance_history(
        db=db,
        equipment_id=equipment_id,
        page=page,
        per_page=per_page,
    )

    equipment = await equipment_service.get_equipment(db, equipment_id)
    items = []

    for m in records:
        items.append(
            MaintenanceResponse(
                id=m.id,
                equipment_id=m.equipment_id,
                maintenance_type=m.maintenance_type,
                status=m.status,
                description=m.description,
                issues_found=m.issues_found,
                work_performed=m.work_performed,
                scheduled_date=m.scheduled_date,
                started_at=m.started_at,
                completed_at=m.completed_at,
                condition_before=m.condition_before,
                condition_after=m.condition_after,
                parts_cost=m.parts_cost,
                labor_cost=m.labor_cost,
                total_cost=m.total_cost,
                external_vendor=m.external_vendor,
                vendor_invoice=m.vendor_invoice,
                performed_by_id=m.performed_by_id,
                requires_followup=m.requires_followup,
                followup_notes=m.followup_notes,
                followup_date=m.followup_date,
                created_at=m.created_at,
                updated_at=m.updated_at,
                equipment_name=equipment.name if equipment else None,
                equipment_barcode=equipment.barcode if equipment else None,
            )
        )

    return MaintenanceListResponse(
        items=items,
        total=total,
        page=page,
        per_page=per_page,
        pages=math.ceil(total / per_page) if total > 0 else 0,
    )


@router.get("/maintenance/due", response_model=list[EquipmentBriefResponse])
async def get_equipment_due_for_maintenance(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Get equipment that needs maintenance. Staff only."""
    equipment_list = await equipment_service.get_due_maintenance(db)
    return [EquipmentBriefResponse.model_validate(e) for e in equipment_list]


# ============================================================================
# Equipment Alerts Endpoints
# ============================================================================


@router.get("/alerts", response_model=AlertListResponse)
async def get_active_alerts(
    page: int = Query(1, ge=1),
    per_page: int = Query(50, ge=1, le=100),
    priority: Optional[str] = Query(None),
    alert_type: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Get active equipment alerts. Staff only."""
    alerts, total = await equipment_service.get_active_alerts(
        db=db,
        page=page,
        per_page=per_page,
        priority=priority,
        alert_type=alert_type,
    )

    items = []
    for alert in alerts:
        equipment = (
            await equipment_service.get_equipment(db, alert.equipment_id)
            if alert.equipment_id
            else None
        )
        patron = await db.get(User, alert.user_id) if alert.user_id else None

        items.append(
            AlertResponse(
                id=alert.id,
                alert_type=alert.alert_type,
                priority=alert.priority,
                status=alert.status,
                equipment_id=alert.equipment_id,
                checkout_id=alert.checkout_id,
                reservation_id=alert.reservation_id,
                user_id=alert.user_id,
                title=alert.title,
                message=alert.message,
                days_overdue=alert.days_overdue,
                escalation_level=alert.escalation_level,
                created_at=alert.created_at,
                acknowledged_at=alert.acknowledged_at,
                resolved_at=alert.resolved_at,
                equipment_name=equipment.name if equipment else None,
                equipment_barcode=equipment.barcode if equipment else None,
                patron_name=patron.full_name if patron else None,
                patron_email=patron.email if patron else None,
                patron_phone=patron.phone if patron else None,
            )
        )

    return AlertListResponse(
        items=items,
        total=total,
        page=page,
        per_page=per_page,
        pages=math.ceil(total / per_page) if total > 0 else 0,
    )


@router.post("/alerts/{alert_id}/acknowledge", response_model=AlertResponse)
async def acknowledge_alert(
    alert_id: int,
    ack_in: AlertAcknowledge,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Acknowledge an alert. Staff only."""
    alert = await equipment_service.acknowledge_alert(
        db=db,
        alert_id=alert_id,
        staff_id=current_user.id,
        notes=ack_in.notes,
    )

    equipment = (
        await equipment_service.get_equipment(db, alert.equipment_id)
        if alert.equipment_id
        else None
    )
    patron = await db.get(User, alert.user_id) if alert.user_id else None

    return AlertResponse(
        id=alert.id,
        alert_type=alert.alert_type,
        priority=alert.priority,
        status=alert.status,
        equipment_id=alert.equipment_id,
        checkout_id=alert.checkout_id,
        reservation_id=alert.reservation_id,
        user_id=alert.user_id,
        title=alert.title,
        message=alert.message,
        days_overdue=alert.days_overdue,
        escalation_level=alert.escalation_level,
        created_at=alert.created_at,
        acknowledged_at=alert.acknowledged_at,
        resolved_at=alert.resolved_at,
        equipment_name=equipment.name if equipment else None,
        equipment_barcode=equipment.barcode if equipment else None,
        patron_name=patron.full_name if patron else None,
        patron_email=patron.email if patron else None,
        patron_phone=patron.phone if patron else None,
    )


@router.post("/alerts/{alert_id}/resolve", response_model=AlertResponse)
async def resolve_alert(
    alert_id: int,
    resolve_in: AlertResolve,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Resolve an alert. Staff only."""
    alert = await equipment_service.resolve_alert(
        db=db,
        alert_id=alert_id,
        staff_id=current_user.id,
        resolution_notes=resolve_in.resolution_notes,
    )

    equipment = (
        await equipment_service.get_equipment(db, alert.equipment_id)
        if alert.equipment_id
        else None
    )
    patron = await db.get(User, alert.user_id) if alert.user_id else None

    return AlertResponse(
        id=alert.id,
        alert_type=alert.alert_type,
        priority=alert.priority,
        status=alert.status,
        equipment_id=alert.equipment_id,
        checkout_id=alert.checkout_id,
        reservation_id=alert.reservation_id,
        user_id=alert.user_id,
        title=alert.title,
        message=alert.message,
        days_overdue=alert.days_overdue,
        escalation_level=alert.escalation_level,
        created_at=alert.created_at,
        acknowledged_at=alert.acknowledged_at,
        resolved_at=alert.resolved_at,
        equipment_name=equipment.name if equipment else None,
        equipment_barcode=equipment.barcode if equipment else None,
        patron_name=patron.full_name if patron else None,
        patron_email=patron.email if patron else None,
        patron_phone=patron.phone if patron else None,
    )


@router.post("/alerts/process-overdue")
async def process_overdue_alerts(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Create/update alerts for overdue equipment. Staff only."""
    count = await equipment_service.create_overdue_alerts(db)
    return {"alerts_created": count}
