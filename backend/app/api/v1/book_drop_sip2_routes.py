# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Book drop SIP2 device routes."""

from app.core.logging import get_logger

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from ...core.database import get_db
from ...models.book_drop import (
    SIP2Device,
)
from ...models.user import User
from ...schemas.book_drop import (
    SIP2DeviceCreate,
    SIP2DeviceUpdate,
    SIP2DeviceResponse,
)
from ...services.sip2_service import SIP2Service
from .dependencies import require_staff, require_admin

logger = get_logger(__name__)

router = APIRouter()


# =============================================================================
# SIP2 Devices
# =============================================================================


@router.post(
    "/sip2-devices", response_model=SIP2DeviceResponse, status_code=status.HTTP_201_CREATED
)
async def create_sip2_device(
    data: SIP2DeviceCreate,
    staff_user: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """
    Create a new SIP2 device configuration.

    Requires admin role. SIP2 devices are used for integration with
    automated materials handling (AMH) systems.
    """
    # Check for duplicate device_id
    existing = await db.execute(select(SIP2Device).where(SIP2Device.device_id == data.device_id))
    if existing.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Device with ID '{data.device_id}' already exists",
        )

    device = SIP2Device(**data.model_dump())
    db.add(device)
    await db.commit()
    await db.refresh(device)

    logger.info(f"SIP2 device created: {device.device_id} by user {staff_user.id}")
    return device


@router.get("/sip2-devices", response_model=list[SIP2DeviceResponse])
async def list_sip2_devices(
    staff_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """List all SIP2 devices."""
    sip2_service = SIP2Service(db)
    devices = await sip2_service.get_all_devices()
    return devices


@router.get("/sip2-devices/{device_id}", response_model=SIP2DeviceResponse)
async def get_sip2_device(
    device_id: int,
    staff_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """Get SIP2 device details."""
    sip2_service = SIP2Service(db)
    device = await sip2_service.get_device(device_id)

    if not device:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Device not found")

    return device


@router.patch("/sip2-devices/{device_id}", response_model=SIP2DeviceResponse)
async def update_sip2_device(
    device_id: int,
    data: SIP2DeviceUpdate,
    staff_user: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Update SIP2 device configuration."""
    sip2_service = SIP2Service(db)
    device = await sip2_service.get_device(device_id)

    if not device:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Device not found")

    for key, value in data.model_dump(exclude_unset=True).items():
        setattr(device, key, value)

    await db.commit()
    await db.refresh(device)

    logger.info(f"SIP2 device {device_id} updated by user {staff_user.id}")
    return device


@router.post("/sip2-devices/{device_id}/test")
async def test_sip2_device(
    device_id: int,
    staff_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """
    Test connection to a SIP2 device.

    Sends a status check message and returns the result.
    """
    sip2_service = SIP2Service(db)
    device = await sip2_service.get_device(device_id)

    if not device:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Device not found")

    try:
        online = await sip2_service.check_device_status(device)
        await db.commit()

        return {
            "device_id": device.device_id,
            "online": online,
            "status": str(device.status),
            "last_communication": device.last_communication,
            "error_message": device.error_message,
        }

    except Exception as e:
        logger.error(f"SIP2 device test failed: {e}", exc_info=True)
        return {"device_id": device.device_id, "online": False, "error": str(e)}
