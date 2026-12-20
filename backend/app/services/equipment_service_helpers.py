# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Reservation and alert helpers shared by the equipment services."""

from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.equipment import (
    EquipmentAlert,
    EquipmentReservation,
    EquipmentReservationStatus,
)
from app.core.datetime_utils import utc_now


# ============================================================================
# Helper Functions
# ============================================================================


async def _get_active_reservation(
    db: AsyncSession,
    equipment_id: int,
    patron_id: int,
) -> Optional[EquipmentReservation]:
    result = await db.execute(
        select(EquipmentReservation).where(
            EquipmentReservation.equipment_id == equipment_id,
            EquipmentReservation.user_id == patron_id,
            EquipmentReservation.status.in_(
                [
                    EquipmentReservationStatus.CONFIRMED,
                    EquipmentReservationStatus.READY_FOR_PICKUP,
                ]
            ),
        )
    )
    return result.scalar_one_or_none()


async def _get_next_reservation(
    db: AsyncSession,
    equipment_id: int,
) -> Optional[EquipmentReservation]:
    result = await db.execute(
        select(EquipmentReservation)
        .where(
            EquipmentReservation.equipment_id == equipment_id,
            EquipmentReservation.status.in_(
                [
                    EquipmentReservationStatus.PENDING,
                    EquipmentReservationStatus.CONFIRMED,
                ]
            ),
        )
        .order_by(EquipmentReservation.position)
    )
    return result.scalar_one_or_none()


async def _has_pending_reservations(
    db: AsyncSession,
    equipment_id: int,
) -> bool:
    result = await db.execute(
        select(func.count())
        .select_from(EquipmentReservation)
        .where(
            EquipmentReservation.equipment_id == equipment_id,
            EquipmentReservation.status.in_(
                [
                    EquipmentReservationStatus.PENDING,
                    EquipmentReservationStatus.CONFIRMED,
                    EquipmentReservationStatus.READY_FOR_PICKUP,
                ]
            ),
        )
    )
    count = result.scalar() or 0
    return count > 0


async def _promote_reservations(
    db: AsyncSession,
    equipment_id: int,
) -> None:
    result = await db.execute(
        select(EquipmentReservation)
        .where(
            EquipmentReservation.equipment_id == equipment_id,
            EquipmentReservation.status.in_(
                [
                    EquipmentReservationStatus.PENDING,
                    EquipmentReservationStatus.CONFIRMED,
                ]
            ),
        )
        .order_by(EquipmentReservation.position)
    )
    reservations = result.scalars().all()

    for i, reservation in enumerate(reservations, 1):
        reservation.position = i


async def _resolve_overdue_alerts(
    db: AsyncSession,
    checkout_id: int,
) -> None:
    result = await db.execute(
        select(EquipmentAlert).where(
            EquipmentAlert.checkout_id == checkout_id,
            EquipmentAlert.alert_type.in_(["overdue", "severely_overdue"]),
            EquipmentAlert.status.in_(["active", "acknowledged"]),
        )
    )
    alerts = result.scalars().all()

    for alert in alerts:
        alert.status = "resolved"
        alert.resolved_at = utc_now()
        alert.resolution_notes = "Equipment returned"
