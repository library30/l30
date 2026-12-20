# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Equipment CRUD and borrowing agreement operations."""

from datetime import date, timedelta
from typing import Optional, Tuple

from fastapi import HTTPException, status
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.equipment import (
    AgreementStatus,
    Equipment,
    EquipmentAgreement,
    EquipmentCondition,
    EquipmentStatus,
    EquipmentType,
    get_agreement_template,
)
from app.core.datetime_utils import ensure_utc, utc_now


# ============================================================================
# Equipment CRUD Operations
# ============================================================================


async def create_equipment(
    db: AsyncSession,
    data: dict,
    created_by_id: int,
) -> Equipment:
    equipment = Equipment(
        **data,
        created_by_id=created_by_id,
        status=EquipmentStatus.AVAILABLE,
        condition=EquipmentCondition.GOOD,
    )

    # Calculate next maintenance date if schedule is set
    if equipment.maintenance_schedule_days:
        equipment.next_maintenance_date = date.today() + timedelta(
            days=equipment.maintenance_schedule_days
        )

    db.add(equipment)
    await db.commit()
    await db.refresh(equipment)
    return equipment


async def get_equipment(
    db: AsyncSession,
    equipment_id: int,
) -> Optional[Equipment]:
    result = await db.execute(select(Equipment).where(Equipment.id == equipment_id))
    return result.scalar_one_or_none()


async def get_equipment_by_barcode(
    db: AsyncSession,
    barcode: str,
) -> Optional[Equipment]:
    result = await db.execute(select(Equipment).where(Equipment.barcode == barcode))
    return result.scalar_one_or_none()


async def list_equipment(
    db: AsyncSession,
    page: int = 1,
    per_page: int = 20,
    equipment_type: Optional[EquipmentType] = None,
    status: Optional[EquipmentStatus] = None,
    condition: Optional[EquipmentCondition] = None,
    location: Optional[str] = None,
    search: Optional[str] = None,
    available_only: bool = False,
) -> Tuple[list[Equipment], int]:
    query = select(Equipment).where(Equipment.status != EquipmentStatus.RETIRED)

    if equipment_type:
        query = query.where(Equipment.equipment_type == equipment_type)
    if status:
        query = query.where(Equipment.status == status)
    if condition:
        query = query.where(Equipment.condition == condition)
    if location:
        safe_location = location.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        query = query.where(Equipment.location.ilike(f"%{safe_location}%"))
    if search:
        safe_search = search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        query = query.where(
            or_(
                Equipment.name.ilike(f"%{safe_search}%"),
                Equipment.barcode.ilike(f"%{safe_search}%"),
                Equipment.serial_number.ilike(f"%{safe_search}%"),
                Equipment.manufacturer.ilike(f"%{safe_search}%"),
                Equipment.model.ilike(f"%{safe_search}%"),
            )
        )
    if available_only:
        query = query.where(Equipment.status == EquipmentStatus.AVAILABLE)

    # Count total
    count_query = select(func.count()).select_from(query.subquery())
    total = (await db.execute(count_query)).scalar() or 0

    # Paginate
    offset = (page - 1) * per_page
    query = query.order_by(Equipment.name).offset(offset).limit(per_page)

    result = await db.execute(query)
    items = result.scalars().all()

    return list(items), total


async def update_equipment(
    db: AsyncSession,
    equipment_id: int,
    data: dict,
) -> Optional[Equipment]:
    equipment = await get_equipment(db, equipment_id)
    if not equipment:
        return None

    for key, value in data.items():
        if value is not None and hasattr(equipment, key):
            setattr(equipment, key, value)

    await db.commit()
    await db.refresh(equipment)
    return equipment


async def retire_equipment(
    db: AsyncSession,
    equipment_id: int,
    notes: Optional[str] = None,
) -> Optional[Equipment]:
    equipment = await get_equipment(db, equipment_id)
    if not equipment:
        return None

    if equipment.status == EquipmentStatus.CHECKED_OUT:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot retire equipment that is currently checked out",
        )

    equipment.status = EquipmentStatus.RETIRED
    equipment.retired_at = utc_now()
    if notes:
        equipment.notes = (equipment.notes or "") + f"\nRetired: {notes}"

    await db.commit()
    await db.refresh(equipment)
    return equipment


# ============================================================================
# Agreement Operations
# ============================================================================


async def get_or_create_agreement(
    db: AsyncSession,
    user_id: int,
    equipment_types: Optional[list[EquipmentType]] = None,
) -> EquipmentAgreement:
    # Check for existing valid agreement
    result = await db.execute(
        select(EquipmentAgreement)
        .where(
            EquipmentAgreement.user_id == user_id,
            EquipmentAgreement.status.in_([AgreementStatus.PENDING, AgreementStatus.SIGNED]),
        )
        .order_by(EquipmentAgreement.created_at.desc())
    )
    existing = result.scalar_one_or_none()

    if existing and existing.status == AgreementStatus.SIGNED:
        # Check if still valid (ensure_utc handles naive datetimes from SQLite)
        if existing.valid_until and utc_now() > ensure_utc(existing.valid_until):
            existing.status = AgreementStatus.EXPIRED
            await db.commit()
        else:
            return existing

    if existing and existing.status == AgreementStatus.PENDING:
        return existing

    # Create new agreement
    types_covered = None
    if equipment_types:
        types_covered = ",".join([t.value for t in equipment_types])

    # Use type-specific template when a single equipment type is specified
    primary_type = equipment_types[0] if equipment_types and len(equipment_types) == 1 else None
    agreement_text = get_agreement_template(primary_type)

    agreement = EquipmentAgreement(
        user_id=user_id,
        agreement_text=agreement_text,
        status=AgreementStatus.PENDING,
        equipment_types_covered=types_covered,
    )
    db.add(agreement)
    await db.commit()
    await db.refresh(agreement)
    return agreement


async def sign_agreement(
    db: AsyncSession,
    agreement_id: int,
    user_id: int,
    signature: str,
    ip_address: Optional[str] = None,
) -> EquipmentAgreement:
    result = await db.execute(
        select(EquipmentAgreement)
        .where(
            EquipmentAgreement.id == agreement_id,
            EquipmentAgreement.user_id == user_id,
        )
        .with_for_update()
    )
    agreement = result.scalar_one_or_none()

    if not agreement:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agreement not found")

    if agreement.status == AgreementStatus.SIGNED:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Agreement already signed"
        )

    if agreement.status != AgreementStatus.PENDING:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cannot sign agreement with status: {agreement.status}",
        )

    agreement.signature = signature
    agreement.signed_at = utc_now()
    agreement.ip_address = ip_address
    agreement.status = AgreementStatus.SIGNED
    agreement.valid_from = utc_now()
    agreement.valid_until = utc_now() + timedelta(days=365)  # Valid for 1 year

    await db.commit()
    await db.refresh(agreement)
    return agreement


async def check_patron_agreement(
    db: AsyncSession,
    user_id: int,
    equipment_type: Optional[EquipmentType] = None,
) -> Tuple[bool, Optional[EquipmentAgreement]]:
    query = select(EquipmentAgreement).where(
        EquipmentAgreement.user_id == user_id,
        EquipmentAgreement.status == AgreementStatus.SIGNED,
    )

    result = await db.execute(query)
    agreements = result.scalars().all()

    for agreement in agreements:
        # Check validity (ensure_utc handles naive datetimes from SQLite)
        if agreement.valid_until and utc_now() > ensure_utc(agreement.valid_until):
            agreement.status = AgreementStatus.EXPIRED
            continue

        # Check equipment type coverage
        # `equipment_type` may be a plain str (e.g. Equipment.equipment_type,
        # which is a String(50) column, not a SQLAlchemy enum type) or an
        # EquipmentType member (e.g. from a FastAPI query param) — handle both.
        if equipment_type and agreement.equipment_types_covered:
            covered_types = agreement.equipment_types_covered.split(",")
            equipment_type_value = (
                equipment_type.value if hasattr(equipment_type, "value") else equipment_type
            )
            if equipment_type_value not in covered_types:
                continue

        return True, agreement

    await db.commit()
    return False, None


async def revoke_agreement(
    db: AsyncSession,
    agreement_id: int,
    revoked_by_id: int,
    reason: str,
) -> EquipmentAgreement:
    result = await db.execute(
        select(EquipmentAgreement).where(EquipmentAgreement.id == agreement_id)
    )
    agreement = result.scalar_one_or_none()

    if not agreement:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agreement not found")

    agreement.status = AgreementStatus.REVOKED
    agreement.revoked_at = utc_now()
    agreement.revoked_by_id = revoked_by_id
    agreement.revocation_reason = reason

    await db.commit()
    await db.refresh(agreement)
    return agreement
