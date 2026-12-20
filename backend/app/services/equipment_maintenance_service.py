# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Equipment maintenance and alert operations."""

from datetime import date, timedelta
from decimal import Decimal
from typing import Optional, Tuple

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.equipment import (
    Equipment,
    EquipmentAlert,
    EquipmentCheckout,
    EquipmentCondition,
    EquipmentConditionLog,
    EquipmentMaintenance,
    EquipmentStatus,
    EquipmentMaintenanceStatus,
    EquipmentMaintenanceType,
    EquipmentReservationStatus,
)
from app.core.datetime_utils import utc_now
from app.services.equipment_core_service import get_equipment
from app.services.equipment_service_helpers import _get_next_reservation


# ============================================================================
# Maintenance Operations
# ============================================================================


async def schedule_maintenance(
    db: AsyncSession,
    equipment_id: int,
    maintenance_type: EquipmentMaintenanceType,
    scheduled_date: Optional[date] = None,
    description: Optional[str] = None,
    staff_id: Optional[int] = None,
) -> EquipmentMaintenance:
    equipment = await get_equipment(db, equipment_id)
    if not equipment:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Equipment not found")

    maintenance = EquipmentMaintenance(
        equipment_id=equipment_id,
        maintenance_type=maintenance_type,
        status=EquipmentMaintenanceStatus.SCHEDULED,
        description=description,
        scheduled_date=scheduled_date or date.today(),
        condition_before=equipment.condition,
        performed_by_id=staff_id,
    )
    db.add(maintenance)

    await db.commit()
    await db.refresh(maintenance)
    return maintenance


async def start_maintenance(
    db: AsyncSession,
    maintenance_id: int,
    staff_id: int,
) -> EquipmentMaintenance:
    result = await db.execute(
        select(EquipmentMaintenance)
        .where(EquipmentMaintenance.id == maintenance_id)
        .with_for_update()
    )
    maintenance = result.scalar_one_or_none()

    if not maintenance:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Maintenance record not found"
        )

    if maintenance.status != EquipmentMaintenanceStatus.SCHEDULED:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cannot start maintenance with status: {maintenance.status}",
        )

    # Update equipment status
    equipment = await get_equipment(db, maintenance.equipment_id)
    if equipment and equipment.status == EquipmentStatus.AVAILABLE:
        equipment.status = EquipmentStatus.IN_MAINTENANCE

    maintenance.status = EquipmentMaintenanceStatus.IN_PROGRESS
    maintenance.started_at = utc_now()
    maintenance.performed_by_id = staff_id

    await db.commit()
    await db.refresh(maintenance)
    return maintenance


async def complete_maintenance(
    db: AsyncSession,
    maintenance_id: int,
    staff_id: int,
    work_performed: str,
    condition_after: EquipmentCondition,
    issues_found: Optional[str] = None,
    parts_cost: Decimal = Decimal("0.00"),
    labor_cost: Decimal = Decimal("0.00"),
    external_vendor: Optional[str] = None,
    vendor_invoice: Optional[str] = None,
    requires_followup: bool = False,
    followup_notes: Optional[str] = None,
    followup_date: Optional[date] = None,
) -> EquipmentMaintenance:
    result = await db.execute(
        select(EquipmentMaintenance)
        .where(EquipmentMaintenance.id == maintenance_id)
        .with_for_update()
    )
    maintenance = result.scalar_one_or_none()

    if not maintenance:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Maintenance record not found"
        )

    if maintenance.status not in [
        EquipmentMaintenanceStatus.SCHEDULED,
        EquipmentMaintenanceStatus.IN_PROGRESS,
    ]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cannot complete maintenance with status: {maintenance.status}",
        )

    # Update maintenance
    maintenance.status = EquipmentMaintenanceStatus.COMPLETED
    maintenance.completed_at = utc_now()
    maintenance.work_performed = work_performed
    maintenance.condition_after = condition_after
    maintenance.issues_found = issues_found
    maintenance.parts_cost = parts_cost
    maintenance.labor_cost = labor_cost
    maintenance.external_vendor = external_vendor
    maintenance.vendor_invoice = vendor_invoice
    maintenance.requires_followup = requires_followup
    maintenance.followup_notes = followup_notes
    maintenance.followup_date = followup_date
    maintenance.performed_by_id = staff_id

    # Update equipment
    equipment = await get_equipment(db, maintenance.equipment_id)
    if equipment:
        # Record condition change
        if equipment.condition != condition_after:
            condition_log = EquipmentConditionLog(
                equipment_id=equipment.id,
                previous_condition=equipment.condition,
                new_condition=condition_after,
                change_reason="Maintenance completed",
                maintenance_id=maintenance_id,
                recorded_by_id=staff_id,
            )
            db.add(condition_log)
            equipment.condition = condition_after

        # Update maintenance dates
        equipment.last_maintenance_date = date.today()
        if equipment.maintenance_schedule_days:
            equipment.next_maintenance_date = date.today() + timedelta(
                days=equipment.maintenance_schedule_days
            )

        # Check for next reservation before setting available
        next_reservation = await _get_next_reservation(db, equipment.id)
        if next_reservation:
            equipment.status = EquipmentStatus.RESERVED
            next_reservation.status = EquipmentReservationStatus.READY_FOR_PICKUP
            next_reservation.notified_at = utc_now()
            next_reservation.pickup_deadline = utc_now() + timedelta(days=2)
        else:
            equipment.status = EquipmentStatus.AVAILABLE

    await db.commit()
    await db.refresh(maintenance)
    return maintenance


async def get_maintenance_history(
    db: AsyncSession,
    equipment_id: int,
    page: int = 1,
    per_page: int = 20,
) -> Tuple[list[EquipmentMaintenance], int]:
    query = select(EquipmentMaintenance).where(EquipmentMaintenance.equipment_id == equipment_id)

    # Count total
    count_query = select(func.count()).select_from(query.subquery())
    total = (await db.execute(count_query)).scalar() or 0

    # Paginate
    offset = (page - 1) * per_page
    query = query.order_by(EquipmentMaintenance.created_at.desc()).offset(offset).limit(per_page)

    result = await db.execute(query)
    items = result.scalars().all()

    return list(items), total


async def get_due_maintenance(
    db: AsyncSession,
) -> list[Equipment]:
    today = date.today()
    result = await db.execute(
        select(Equipment)
        .where(
            Equipment.status != EquipmentStatus.RETIRED,
            Equipment.next_maintenance_date <= today,
        )
        .order_by(Equipment.next_maintenance_date)
    )
    return list(result.scalars().all())


# ============================================================================
# Alert Operations
# ============================================================================


async def get_active_alerts(
    db: AsyncSession,
    page: int = 1,
    per_page: int = 50,
    priority: Optional[str] = None,
    alert_type: Optional[str] = None,
) -> Tuple[list[EquipmentAlert], int]:
    query = select(EquipmentAlert).where(EquipmentAlert.status.in_(["active", "acknowledged"]))

    if priority:
        query = query.where(EquipmentAlert.priority == priority)
    if alert_type:
        query = query.where(EquipmentAlert.alert_type == alert_type)

    # Count total
    count_query = select(func.count()).select_from(query.subquery())
    total = (await db.execute(count_query)).scalar() or 0

    # Paginate with priority ordering
    offset = (page - 1) * per_page
    query = (
        query.order_by(
            # Urgent first
            EquipmentAlert.priority.desc(),
            EquipmentAlert.created_at.desc(),
        )
        .offset(offset)
        .limit(per_page)
    )

    result = await db.execute(query)
    items = result.scalars().all()

    return list(items), total


async def acknowledge_alert(
    db: AsyncSession,
    alert_id: int,
    staff_id: int,
    notes: Optional[str] = None,
) -> EquipmentAlert:
    result = await db.execute(select(EquipmentAlert).where(EquipmentAlert.id == alert_id))
    alert = result.scalar_one_or_none()

    if not alert:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Alert not found")

    alert.status = "acknowledged"
    alert.acknowledged_by_id = staff_id
    alert.acknowledged_at = utc_now()
    if notes:
        alert.message = (alert.message or "") + f"\nAcknowledged: {notes}"

    await db.commit()
    await db.refresh(alert)
    return alert


async def resolve_alert(
    db: AsyncSession,
    alert_id: int,
    staff_id: int,
    resolution_notes: str,
) -> EquipmentAlert:
    result = await db.execute(select(EquipmentAlert).where(EquipmentAlert.id == alert_id))
    alert = result.scalar_one_or_none()

    if not alert:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Alert not found")

    alert.status = "resolved"
    alert.resolved_by_id = staff_id
    alert.resolved_at = utc_now()
    alert.resolution_notes = resolution_notes

    await db.commit()
    await db.refresh(alert)
    return alert


async def create_overdue_alerts(
    db: AsyncSession,
) -> int:
    now = utc_now()
    alerts_created = 0

    # Find overdue checkouts
    overdue_result = await db.execute(
        select(EquipmentCheckout).where(
            EquipmentCheckout.status.in_(["active", "overdue"]),
            EquipmentCheckout.due_date < now,
        )
    )
    overdue_checkouts = overdue_result.scalars().all()

    for checkout in overdue_checkouts:
        # Update status
        checkout.status = "overdue"

        days_overdue = (now - checkout.due_date).days

        # Check for existing alert
        existing_result = await db.execute(
            select(EquipmentAlert).where(
                EquipmentAlert.checkout_id == checkout.id,
                EquipmentAlert.alert_type.in_(["overdue", "severely_overdue"]),
                EquipmentAlert.status.in_(["active", "acknowledged"]),
            )
        )
        existing_alert = existing_result.scalar_one_or_none()

        # Determine priority based on days overdue
        # Equipment overdue is more urgent than books
        if days_overdue >= 14:
            alert_type = "severely_overdue"
            priority = "urgent"
        elif days_overdue >= 7:
            alert_type = "overdue"
            priority = "high"
        elif days_overdue >= 3:
            alert_type = "overdue"
            priority = "medium"
        else:
            alert_type = "overdue"
            priority = "medium"

        equipment = await get_equipment(db, checkout.equipment_id)
        equipment_name = equipment.name if equipment else "Unknown equipment"

        if existing_alert:
            # Update existing alert
            existing_alert.days_overdue = days_overdue
            existing_alert.alert_type = alert_type
            existing_alert.priority = priority
            existing_alert.escalation_level = min(days_overdue // 7, 3)
            existing_alert.last_escalated_at = now
        else:
            # Create new alert
            alert = EquipmentAlert(
                alert_type=alert_type,
                priority=priority,
                status="active",
                equipment_id=checkout.equipment_id,
                checkout_id=checkout.id,
                user_id=checkout.user_id,
                title=f"Overdue equipment: {equipment_name}",
                message=f"Equipment {days_overdue} day(s) overdue. Patron should be contacted.",
                days_overdue=days_overdue,
            )
            db.add(alert)
            alerts_created += 1

    await db.commit()
    return alerts_created
