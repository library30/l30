# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Database SUSHI (COUNTER) credential routes."""

from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ...core.database import get_db
from ...core.encryption import encrypt_token
from ...core.shortcuts import get_or_404
from ...models.database_subscription import (
    DatabaseVendor,
    SUSHICredential,
)
from ...models.user import User, UserRole
from ...schemas.database_subscription import (
    SUSHICredentialCreate,
    SUSHICredentialResponse,
    SUSHICredentialUpdate,
)
from .auth import get_current_user
from .dependencies import require_staff

router = APIRouter()


# ============ SUSHI CREDENTIALS ============


def _sushi_credential_to_response(cred: SUSHICredential) -> SUSHICredentialResponse:
    return SUSHICredentialResponse(
        id=cred.id,
        vendor_id=cred.vendor_id,
        label=cred.label,
        base_url=cred.base_url,
        customer_id=cred.customer_id,
        requestor_id=cred.requestor_id,
        platform=cred.platform,
        has_api_key=bool(cred.api_key),
        is_active=cred.is_active,
        last_harvest_at=cred.last_harvest_at,
        last_harvest_status=cred.last_harvest_status,
        last_harvest_error=cred.last_harvest_error,
        notes=cred.notes,
        created_at=cred.created_at,
        updated_at=cred.updated_at,
    )


@router.get("/sushi-credentials", response_model=List[SUSHICredentialResponse])
async def list_sushi_credentials(
    vendor_id: Optional[int] = Query(None, gt=0),
    include_inactive: bool = False,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List SUSHI credentials (staff only). Filter by vendor or active state."""
    await require_staff(current_user)

    query = select(SUSHICredential)
    if vendor_id is not None:
        query = query.where(SUSHICredential.vendor_id == vendor_id)
    if not include_inactive:
        query = query.where(SUSHICredential.is_active.is_(True))
    query = query.order_by(SUSHICredential.vendor_id, SUSHICredential.label)

    result = await db.execute(query)
    return [_sushi_credential_to_response(c) for c in result.scalars().all()]


@router.post(
    "/sushi-credentials",
    response_model=SUSHICredentialResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_sushi_credential(
    cred_in: SUSHICredentialCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Create a SUSHI credential for a vendor (staff only)."""
    await require_staff(current_user)

    await get_or_404(db, DatabaseVendor, cred_in.vendor_id, "Vendor not found")

    existing = await db.execute(
        select(SUSHICredential).where(
            SUSHICredential.vendor_id == cred_in.vendor_id,
            SUSHICredential.label == cred_in.label,
        )
    )
    if existing.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="A SUSHI credential with this label already exists for the vendor",
        )

    data = cred_in.model_dump()
    plain_api_key = data.pop("api_key", None)
    cred = SUSHICredential(**data)
    if plain_api_key:
        cred.api_key = encrypt_token(plain_api_key)

    db.add(cred)
    await db.commit()
    await db.refresh(cred)
    return _sushi_credential_to_response(cred)


@router.put("/sushi-credentials/{cred_id}", response_model=SUSHICredentialResponse)
async def update_sushi_credential(
    cred_id: int,
    cred_update: SUSHICredentialUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Update a SUSHI credential (staff only). Send api_key only to rotate it."""
    await require_staff(current_user)

    cred = await get_or_404(db, SUSHICredential, cred_id, "SUSHI credential not found")

    update_data = cred_update.model_dump(exclude_unset=True)
    new_api_key = update_data.pop("api_key", None)
    new_label = update_data.get("label")
    if new_label and new_label != cred.label:
        dup = await db.execute(
            select(SUSHICredential).where(
                SUSHICredential.vendor_id == cred.vendor_id,
                SUSHICredential.label == new_label,
                SUSHICredential.id != cred_id,
            )
        )
        if dup.scalar_one_or_none():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="A SUSHI credential with this label already exists for the vendor",
            )

    for field, value in update_data.items():
        setattr(cred, field, value)
    if new_api_key is not None:
        cred.api_key = encrypt_token(new_api_key) if new_api_key else None

    await db.commit()
    await db.refresh(cred)
    return _sushi_credential_to_response(cred)


@router.delete("/sushi-credentials/{cred_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_sushi_credential(
    cred_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Delete a SUSHI credential (admin only)."""
    if current_user.role not in [UserRole.ADMIN, UserRole.SUPER_ADMIN, UserRole.DIRECTOR]:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only admins can delete SUSHI credentials",
        )

    cred = await get_or_404(db, SUSHICredential, cred_id, "SUSHI credential not found")
    await db.delete(cred)
    await db.commit()
