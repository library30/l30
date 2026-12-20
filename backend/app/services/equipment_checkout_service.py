# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Equipment checkout, return, renewal, and lost/damaged operations."""

from app.core.logging import get_logger
from datetime import timedelta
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
    EquipmentStatus,
    EquipmentReservationStatus,
)
from app.models.fine import Fine, FineStatus, FineType
from app.models.user import User
from app.core.audit_log import audit_log_event
from app.core.datetime_utils import utc_now
from app.services import operations_audit_service as ops_audit
from app.services.equipment_core_service import (
    check_patron_agreement,
    get_equipment,
    get_equipment_by_barcode,
)
from app.services.equipment_service_helpers import (
    _get_active_reservation,
    _get_next_reservation,
    _has_pending_reservations,
    _resolve_overdue_alerts,
)

logger = get_logger(__name__)


# ============================================================================
# Checkout Operations
# ============================================================================


async def checkout_equipment(
    db: AsyncSession,
    equipment_id: int,
    patron_id: int,
    staff_id: Optional[int] = None,
    notes: Optional[str] = None,
    deposit_collected: bool = False,
) -> EquipmentCheckout:
    # Lock equipment
    result = await db.execute(
        select(Equipment).where(Equipment.id == equipment_id).with_for_update()
    )
    equipment = result.scalar_one_or_none()

    if not equipment:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Equipment not found")

    # Check equipment availability
    if equipment.status != EquipmentStatus.AVAILABLE:
        # Check if there's a confirmed reservation for this patron
        reservation = await _get_active_reservation(db, equipment_id, patron_id)
        if not reservation or reservation.status != EquipmentReservationStatus.READY_FOR_PICKUP:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Equipment not available (status: {equipment.status})",
            )

    # Check patron exists and is active
    patron_result = await db.execute(select(User).where(User.id == patron_id))
    patron = patron_result.scalar_one_or_none()

    if not patron or not patron.is_active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Patron not found or account is inactive",
        )

    # Check if agreement is required
    if equipment.requires_agreement:
        has_agreement, agreement = await check_patron_agreement(
            db, patron_id, equipment.equipment_type
        )
        if not has_agreement:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Equipment requires signed agreement before checkout. Please sign the equipment lending agreement first.",
            )
    else:
        agreement = None

    # Check for existing active checkout
    existing = await db.execute(
        select(EquipmentCheckout)
        .where(
            EquipmentCheckout.equipment_id == equipment_id,
            EquipmentCheckout.status == "active",
        )
        .with_for_update()
    )
    if existing.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Equipment is already checked out"
        )

    # Check patron's equipment checkout limit (default 3)
    # Lock patron's active checkout rows to prevent concurrent limit bypass
    locked_checkouts = await db.execute(
        select(EquipmentCheckout)
        .where(
            EquipmentCheckout.user_id == patron_id,
            EquipmentCheckout.status.in_(["active", "overdue"]),
        )
        .with_for_update()
    )
    active_count = len(locked_checkouts.scalars().all())
    max_equipment_checkouts = 3  # Could be made configurable

    if active_count >= max_equipment_checkouts:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Equipment checkout limit reached ({active_count}/{max_equipment_checkouts})",
        )

    # Check if deposit is required but not collected
    if equipment.deposit_required and not deposit_collected:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Deposit of ${equipment.deposit_amount} is required for this equipment. Please collect deposit before checkout.",
        )

    # Create checkout with deposit tracking
    due_date = utc_now() + timedelta(days=equipment.max_checkout_days)
    checkout = EquipmentCheckout(
        equipment_id=equipment_id,
        user_id=patron_id,
        status="active",
        due_date=due_date,
        condition_at_checkout=equipment.condition,
        checkout_notes=notes,
        checked_out_by_id=staff_id,
        agreement_id=agreement.id if agreement else None,
        # Deposit tracking
        deposit_amount=equipment.deposit_amount if equipment.deposit_required else Decimal("0.00"),
        deposit_collected=deposit_collected and equipment.deposit_required,
        deposit_collected_at=utc_now()
        if (deposit_collected and equipment.deposit_required)
        else None,
    )
    db.add(checkout)

    # Update equipment status
    equipment.status = EquipmentStatus.CHECKED_OUT
    equipment.total_checkouts += 1

    # Update reservation if applicable
    reservation = await _get_active_reservation(db, equipment_id, patron_id)
    if reservation:
        reservation.status = EquipmentReservationStatus.CHECKED_OUT

    try:
        await db.commit()
    except Exception:
        await db.rollback()
        logger.exception("Failed to checkout equipment")
        raise
    await db.refresh(checkout)
    return checkout


async def return_equipment(
    db: AsyncSession,
    checkout_id: int,
    condition_at_return: EquipmentCondition,
    staff_id: int,
    notes: Optional[str] = None,
    refund_deposit: bool = True,
    deposit_deduction_amount: Optional[Decimal] = None,
    deposit_deduction_reason: Optional[str] = None,
) -> EquipmentCheckout:
    # Lock checkout
    result = await db.execute(
        select(EquipmentCheckout).where(EquipmentCheckout.id == checkout_id).with_for_update()
    )
    checkout = result.scalar_one_or_none()

    if not checkout:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Checkout not found")

    if checkout.status not in ["active", "overdue"]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cannot return checkout with status: {checkout.status}",
        )

    # Get equipment
    equipment = await get_equipment(db, checkout.equipment_id)
    if not equipment:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Equipment not found")

    # Calculate fine if overdue
    now = utc_now()
    if now > checkout.due_date:
        overdue_days = (now - checkout.due_date).days
        fine_amount = Decimal(overdue_days) * equipment.fine_per_day
        checkout.fine_amount = fine_amount

        # Create fine record
        fine = Fine(
            user_id=checkout.user_id,
            fine_type=FineType.overdue,
            status=FineStatus.unpaid,
            amount=fine_amount,
            description=f"Overdue equipment: {equipment.name} ({overdue_days} days)",
        )
        db.add(fine)

    # Record condition change if different
    if condition_at_return != checkout.condition_at_checkout:
        condition_log = EquipmentConditionLog(
            equipment_id=equipment.id,
            previous_condition=checkout.condition_at_checkout,
            new_condition=condition_at_return,
            change_reason="Return inspection",
            notes=notes,
            checkout_id=checkout_id,
            recorded_by_id=staff_id,
        )
        db.add(condition_log)
        equipment.condition = condition_at_return

    # Update checkout
    checkout.status = "returned"
    checkout.returned_at = now
    checkout.condition_at_return = condition_at_return
    checkout.return_notes = notes
    checkout.returned_to_id = staff_id

    # Process deposit refund if deposit was collected
    deposit_audit_event: Optional[str] = None
    deposit_audit_amount: Decimal = Decimal("0")
    deposit_audit_refund: Decimal = Decimal("0")
    deposit_audit_reason: Optional[str] = None
    if checkout.deposit_collected and checkout.deposit_amount > Decimal("0"):
        if refund_deposit:
            # Calculate refund amount (full or partial)
            if deposit_deduction_amount and deposit_deduction_amount > Decimal("0"):
                refund_amount = max(
                    Decimal("0"), checkout.deposit_amount - deposit_deduction_amount
                )
                checkout.deposit_deduction_reason = deposit_deduction_reason or "Deduction applied"
                deposit_audit_event = "deducted"
                deposit_audit_amount = min(deposit_deduction_amount, checkout.deposit_amount)
                deposit_audit_refund = refund_amount
                deposit_audit_reason = checkout.deposit_deduction_reason
            else:
                refund_amount = checkout.deposit_amount
                deposit_audit_event = "refunded"
                deposit_audit_refund = refund_amount

            checkout.deposit_refunded = True
            checkout.deposit_refunded_at = now
            checkout.deposit_refund_amount = refund_amount
        else:
            # No refund - full deposit kept (e.g., severe damage)
            checkout.deposit_refunded = False
            checkout.deposit_refund_amount = Decimal("0")
            checkout.deposit_deduction_reason = deposit_deduction_reason or "Deposit forfeited"
            deposit_audit_event = "deducted"
            deposit_audit_amount = checkout.deposit_amount
            deposit_audit_refund = Decimal("0")
            deposit_audit_reason = checkout.deposit_deduction_reason

    # Process next reservation
    next_reservation = await _get_next_reservation(db, equipment.id)
    if next_reservation:
        equipment.status = EquipmentStatus.RESERVED
        next_reservation.status = EquipmentReservationStatus.READY_FOR_PICKUP
        next_reservation.notified_at = now
        next_reservation.pickup_deadline = now + timedelta(days=2)

        # Create alert for ready pickup
        alert = EquipmentAlert(
            alert_type="reservation_ready",
            priority="medium",
            status="active",
            equipment_id=equipment.id,
            reservation_id=next_reservation.id,
            user_id=next_reservation.user_id,
            title=f"Equipment ready for pickup: {equipment.name}",
            message=f"Your reserved equipment is ready. Please pick up by {next_reservation.pickup_deadline}",
        )
        db.add(alert)
    else:
        equipment.status = EquipmentStatus.AVAILABLE

    # Resolve any overdue alerts
    await _resolve_overdue_alerts(db, checkout_id)

    # Audit deposit refund / deduction (financial event - must hit BOTH systems)
    if deposit_audit_event == "deducted":
        await ops_audit.log_equipment_deposit_deducted(
            db,
            patron_id=checkout.user_id,
            equipment_id=equipment.id,
            checkout_id=checkout.id,
            deposit_amount_cents=int(checkout.deposit_amount * 100),
            deduction_amount_cents=int(deposit_audit_amount * 100),
            refund_amount_cents=int(deposit_audit_refund * 100),
            reason=deposit_audit_reason,
            staff=None,
        )
        audit_log_event(
            event_type="EQUIPMENT_DEPOSIT_DEDUCTED",
            user_id=checkout.user_id,
            severity="WARNING",
            details={
                "checkout_id": checkout.id,
                "equipment_id": equipment.id,
                "deposit_amount": str(checkout.deposit_amount),
                "deduction_amount": str(deposit_audit_amount),
                "refund_amount": str(deposit_audit_refund),
                "reason": deposit_audit_reason,
                "staff_id": staff_id,
            },
        )
    elif deposit_audit_event == "refunded":
        await ops_audit.log_equipment_deposit_refunded(
            db,
            patron_id=checkout.user_id,
            equipment_id=equipment.id,
            checkout_id=checkout.id,
            refund_amount_cents=int(deposit_audit_refund * 100),
            deposit_amount_cents=int(checkout.deposit_amount * 100),
            staff=None,
        )
        audit_log_event(
            event_type="EQUIPMENT_DEPOSIT_REFUNDED",
            user_id=checkout.user_id,
            severity="INFO",
            details={
                "checkout_id": checkout.id,
                "equipment_id": equipment.id,
                "refund_amount": str(deposit_audit_refund),
                "staff_id": staff_id,
            },
        )

    try:
        await db.commit()
    except Exception:
        await db.rollback()
        logger.exception("Failed to return equipment")
        raise
    await db.refresh(checkout)
    return checkout


async def return_equipment_by_barcode(
    db: AsyncSession,
    barcode: str,
    condition_at_return: EquipmentCondition,
    staff_id: int,
    notes: Optional[str] = None,
    refund_deposit: bool = True,
    deposit_deduction_amount: Optional[Decimal] = None,
    deposit_deduction_reason: Optional[str] = None,
) -> EquipmentCheckout:
    equipment = await get_equipment_by_barcode(db, barcode)
    if not equipment:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Equipment not found")

    # Find active checkout
    result = await db.execute(
        select(EquipmentCheckout).where(
            EquipmentCheckout.equipment_id == equipment.id,
            EquipmentCheckout.status.in_(["active", "overdue"]),
        )
    )
    checkout = result.scalar_one_or_none()

    if not checkout:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No active checkout found for this equipment",
        )

    return await return_equipment(
        db,
        checkout.id,
        condition_at_return,
        staff_id,
        notes,
        refund_deposit,
        deposit_deduction_amount,
        deposit_deduction_reason,
    )


async def report_equipment_lost(
    db: AsyncSession,
    checkout_id: int,
    staff_id: int,
    reason: str,
    assess_replacement_fee: bool = True,
    notes: Optional[str] = None,
) -> EquipmentCheckout:
    # Lock checkout
    result = await db.execute(
        select(EquipmentCheckout).where(EquipmentCheckout.id == checkout_id).with_for_update()
    )
    checkout = result.scalar_one_or_none()

    if not checkout:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Checkout not found",
        )

    if checkout.status not in ["active", "overdue"]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cannot report lost on checkout with status: {checkout.status}",
        )

    equipment = await get_equipment(db, checkout.equipment_id)
    if not equipment:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Equipment not found",
        )

    now = utc_now()

    # Update checkout + equipment statuses
    checkout.status = "lost"
    checkout.return_notes = (
        (checkout.return_notes or "")
        + f"\nReported LOST: {reason}"
        + (f"\nNotes: {notes}" if notes else "")
    ).strip()
    equipment.status = EquipmentStatus.LOST

    # Optionally create replacement-cost fine
    fine: Optional[Fine] = None
    if (
        assess_replacement_fee
        and equipment.replacement_cost
        and equipment.replacement_cost > Decimal("0")
        and checkout.user_id is not None
    ):
        fine = Fine(
            user_id=checkout.user_id,
            checkout_id=None,  # equipment_checkouts.id is not the books checkouts.id
            fine_type=FineType.lost_item,
            status=FineStatus.unpaid,
            amount=equipment.replacement_cost,
            description=f"Lost equipment: {equipment.name} (replacement cost)",
            notes=reason,
        )
        db.add(fine)

    # Resolve any existing overdue alerts since item is now lost
    await _resolve_overdue_alerts(db, checkout_id)

    # Flush so the fine row gets an id before audit logging
    await db.flush()

    fee_cents = int(fine.amount * 100) if fine is not None else None

    # ops_audit (DB-queryable)
    await ops_audit.log_equipment_reported_lost(
        db,
        patron_id=checkout.user_id,
        equipment_id=equipment.id,
        checkout_id=checkout.id,
        reason=reason,
        replacement_fee_cents=fee_cents,
        staff=None,
    )
    # audit_log_event (HMAC-signed file)
    audit_log_event(
        event_type="EQUIPMENT_REPORTED_LOST",
        user_id=checkout.user_id,
        severity="WARNING",
        details={
            "checkout_id": checkout.id,
            "equipment_id": equipment.id,
            "equipment_barcode": equipment.barcode,
            "reason": reason,
            "replacement_fee_assessed": fine is not None,
            "replacement_fee_amount": (str(fine.amount) if fine is not None else None),
            "fine_id": fine.id if fine is not None else None,
            "staff_id": staff_id,
            "notes": notes,
            "reported_at": now.isoformat(),
        },
    )

    try:
        await db.commit()
    except Exception:
        await db.rollback()
        logger.exception("Failed to report equipment lost")
        raise
    await db.refresh(checkout)
    return checkout


async def report_equipment_damaged(
    db: AsyncSession,
    checkout_id: int,
    staff_id: int,
    damage_description: str,
    fee_amount: Optional[Decimal] = None,
    notes: Optional[str] = None,
) -> EquipmentCheckout:
    # Lock checkout
    result = await db.execute(
        select(EquipmentCheckout).where(EquipmentCheckout.id == checkout_id).with_for_update()
    )
    checkout = result.scalar_one_or_none()

    if not checkout:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Checkout not found",
        )

    if checkout.status not in ["active", "overdue", "returned"]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cannot report damage on checkout with status: {checkout.status}",
        )

    equipment = await get_equipment(db, checkout.equipment_id)
    if not equipment:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Equipment not found",
        )

    # Record condition change to NEEDS_REPAIR (closest existing condition)
    condition_log = EquipmentConditionLog(
        equipment_id=equipment.id,
        previous_condition=equipment.condition,
        new_condition=EquipmentCondition.NEEDS_REPAIR,
        change_reason="Damage report",
        notes=(damage_description + (f"\n{notes}" if notes else "")),
        checkout_id=checkout_id,
        recorded_by_id=staff_id,
    )
    db.add(condition_log)

    equipment.condition = EquipmentCondition.NEEDS_REPAIR
    equipment.status = EquipmentStatus.DAMAGED

    # Annotate the checkout
    checkout.return_notes = (
        (checkout.return_notes or "")
        + f"\nReported DAMAGED: {damage_description}"
        + (f"\nNotes: {notes}" if notes else "")
    ).strip()

    # Optionally create damage fine
    fine: Optional[Fine] = None
    if fee_amount is not None and fee_amount > Decimal("0") and checkout.user_id is not None:
        fine = Fine(
            user_id=checkout.user_id,
            checkout_id=None,
            fine_type=FineType.damaged_item,
            status=FineStatus.unpaid,
            amount=fee_amount,
            description=f"Damaged equipment: {equipment.name}",
            notes=damage_description,
        )
        db.add(fine)

    await db.flush()

    fee_cents = int(fine.amount * 100) if fine is not None else None

    await ops_audit.log_equipment_reported_damaged(
        db,
        patron_id=checkout.user_id,
        equipment_id=equipment.id,
        checkout_id=checkout.id,
        damage_description=damage_description,
        fee_amount_cents=fee_cents,
        staff=None,
    )
    audit_log_event(
        event_type="EQUIPMENT_REPORTED_DAMAGED",
        user_id=checkout.user_id,
        severity="WARNING",
        details={
            "checkout_id": checkout.id,
            "equipment_id": equipment.id,
            "equipment_barcode": equipment.barcode,
            "damage_description": damage_description,
            "fee_amount": str(fee_amount) if fee_amount is not None else None,
            "fee_assessed": fine is not None,
            "fine_id": fine.id if fine is not None else None,
            "staff_id": staff_id,
            "notes": notes,
        },
    )

    try:
        await db.commit()
    except Exception:
        await db.rollback()
        logger.exception("Failed to report equipment damaged")
        raise
    await db.refresh(checkout)
    return checkout


async def renew_equipment_checkout(
    db: AsyncSession,
    checkout_id: int,
    patron_id: int,
    notes: Optional[str] = None,
) -> EquipmentCheckout:
    result = await db.execute(
        select(EquipmentCheckout)
        .where(
            EquipmentCheckout.id == checkout_id,
            EquipmentCheckout.user_id == patron_id,
        )
        .with_for_update()
    )
    checkout = result.scalar_one_or_none()

    if not checkout:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Checkout not found")

    if checkout.status not in ["active", "overdue"]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Cannot renew this checkout"
        )

    # Get equipment
    equipment = await get_equipment(db, checkout.equipment_id)
    if not equipment:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Equipment not found")

    # Check renewal limit
    if checkout.renewal_count >= equipment.max_renewals:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Renewal limit reached ({checkout.renewal_count}/{equipment.max_renewals})",
        )

    # Check for pending reservations
    has_reservations = await _has_pending_reservations(db, equipment.id)
    if has_reservations:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot renew: equipment has pending reservations",
        )

    # Extend due date
    checkout.due_date = utc_now() + timedelta(days=equipment.max_checkout_days)
    checkout.renewal_count += 1
    checkout.last_renewed_at = utc_now()
    checkout.status = "active"

    if notes:
        checkout.checkout_notes = (checkout.checkout_notes or "") + f"\nRenewal: {notes}"

    try:
        await db.commit()
    except Exception:
        await db.rollback()
        logger.exception("Failed to renew equipment checkout")
        raise
    await db.refresh(checkout)
    return checkout


async def get_patron_equipment_checkouts(
    db: AsyncSession,
    patron_id: int,
    include_history: bool = False,
    page: int = 1,
    per_page: int = 20,
) -> Tuple[list[EquipmentCheckout], int]:
    query = select(EquipmentCheckout).where(EquipmentCheckout.user_id == patron_id)

    if not include_history:
        query = query.where(EquipmentCheckout.status.in_(["active", "overdue"]))

    # Count total
    count_query = select(func.count()).select_from(query.subquery())
    total = (await db.execute(count_query)).scalar() or 0

    # Paginate
    offset = (page - 1) * per_page
    query = query.order_by(EquipmentCheckout.checked_out_at.desc()).offset(offset).limit(per_page)

    result = await db.execute(query)
    items = result.scalars().all()

    return list(items), total
