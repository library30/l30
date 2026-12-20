# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Core RFID operations: readers, tags, tag programming, scan sessions."""

from app.core.logging import get_logger
import secrets
from typing import Optional
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from ..core.error_codes import ErrorCode
from ..core.exceptions import (
    BusinessLogicError,
    ConflictError,
    ResourceNotFoundError,
)
from ..models.catalog import CatalogItem
from ..models.inventory import ItemCopy
from ..models.rfid import (
    RFIDReader,
    RFIDReaderStatus,
    RFIDTag,
    RFIDSession,
    RFIDSessionType,
    RFIDScan,
)
from ..models.user import User
from app.core.datetime_utils import utc_now

logger = get_logger(__name__)


# ============ Core RFID Service Functions ============


async def get_reader(db: AsyncSession, reader_id: int) -> RFIDReader:
    result = await db.execute(select(RFIDReader).where(RFIDReader.id == reader_id))
    reader = result.scalar_one_or_none()
    if not reader:
        raise ResourceNotFoundError(
            code=ErrorCode.RESOURCE_NOT_FOUND, message="RFID reader not found"
        )
    return reader


async def get_tag_by_id(db: AsyncSession, tag_id: str) -> Optional[RFIDTag]:
    result = await db.execute(
        select(RFIDTag)
        .where(RFIDTag.tag_id == tag_id.upper(), RFIDTag.is_active == True)
        .options(selectinload(RFIDTag.item_copy))
    )
    return result.scalar_one_or_none()


async def get_tag_by_barcode(db: AsyncSession, barcode: str) -> Optional[RFIDTag]:
    result = await db.execute(
        select(RFIDTag).where(RFIDTag.item_barcode == barcode, RFIDTag.is_active == True)
    )
    return result.scalar_one_or_none()


async def resolve_tag_to_item(
    db: AsyncSession, tag_id: str
) -> Optional[tuple[RFIDTag, ItemCopy, CatalogItem]]:
    result = await db.execute(
        select(RFIDTag).where(RFIDTag.tag_id == tag_id.upper(), RFIDTag.is_active == True)
    )
    tag = result.scalar_one_or_none()
    if not tag:
        return None

    # Get item copy
    copy_result = await db.execute(
        select(ItemCopy)
        .where(ItemCopy.barcode == tag.item_barcode)
        .options(selectinload(ItemCopy.catalog_item))
    )
    copy = copy_result.scalar_one_or_none()
    if not copy:
        return None

    return (tag, copy, copy.catalog_item)


# ============ Tag Programming ============


async def program_tag(
    db: AsyncSession,
    item_barcode: str,
    reader_id: int,
    user: User,
    tag_type: str = "ISO 15693",
    include_item_data: bool = True,
) -> dict:
    # Verify reader exists and is online
    reader = await get_reader(db, reader_id)
    if reader.status != RFIDReaderStatus.ONLINE:
        raise BusinessLogicError(
            code=ErrorCode.INVALID_STATE, message=f"Reader is not online (status: {reader.status})"
        )

    # Verify item exists
    copy_result = await db.execute(
        select(ItemCopy)
        .where(ItemCopy.barcode == item_barcode)
        .options(selectinload(ItemCopy.catalog_item))
    )
    copy = copy_result.scalar_one_or_none()
    if not copy:
        raise ResourceNotFoundError(
            code=ErrorCode.CATALOG_ITEM_NOT_FOUND, message="Item not found with this barcode"
        )

    # Check if tag already exists for this barcode
    existing_tag = await get_tag_by_barcode(db, item_barcode)
    if existing_tag:
        raise ConflictError(
            code=ErrorCode.RESOURCE_ALREADY_EXISTS,
            message="An active RFID tag already exists for this item",
        )

    # Generate unique tag ID (in production, this comes from the physical tag)
    tag_id = secrets.token_hex(12).upper()

    # Prepare tag data
    tag_data = {}
    if include_item_data and copy.catalog_item:
        tag_data = {
            "title": copy.catalog_item.title[:100] if copy.catalog_item.title else "",
            "author": copy.catalog_item.author[:50] if copy.catalog_item.author else "",
            "isbn": copy.catalog_item.isbn or "",
            "item_type": str(copy.catalog_item.item_type) if copy.catalog_item.item_type else "",
        }

    # Create tag record
    tag = RFIDTag(
        tag_id=tag_id,
        item_barcode=item_barcode,
        security_bit=True,  # Active by default
        eas_enabled=True,
        tag_type=tag_type,
        programmed_by_id=user.id,
        programmed_by_reader_id=reader_id,
        tag_data=tag_data,
    )
    db.add(tag)
    await db.flush()

    logger.info(f"Programmed RFID tag {tag_id} for item {item_barcode}")

    return {
        "success": True,
        "tag_id": tag_id,
        "message": f"Tag programmed successfully for {copy.catalog_item.title if copy.catalog_item else item_barcode}",
        "tag": tag,
    }


async def deactivate_tag(
    db: AsyncSession,
    tag_id: str,
    user: User,
    reason: str,
) -> RFIDTag:
    tag = await get_tag_by_id(db, tag_id)
    if not tag:
        raise ResourceNotFoundError(code=ErrorCode.RESOURCE_NOT_FOUND, message="RFID tag not found")

    tag.is_active = False
    tag.deactivated_at = utc_now()
    tag.deactivation_reason = reason

    logger.info(f"Deactivated RFID tag {tag_id}: {reason}")
    return tag


async def update_tag_security(
    db: AsyncSession,
    tag_id: str,
    security_bit: bool,
) -> RFIDTag:
    tag = await get_tag_by_id(db, tag_id)
    if not tag:
        raise ResourceNotFoundError(code=ErrorCode.RESOURCE_NOT_FOUND, message="RFID tag not found")

    tag.security_bit = security_bit
    tag.updated_at = utc_now()

    logger.info(f"Updated security bit for tag {tag_id} to {security_bit}")
    return tag


# ============ Session Management ============


async def create_session(
    db: AsyncSession,
    session_type: RFIDSessionType,
    reader_id: int,
    operator: User,
    patron_id: Optional[int] = None,
    inventory_audit_id: Optional[int] = None,
    target_location: Optional[str] = None,
) -> RFIDSession:
    # Verify reader exists
    await get_reader(db, reader_id)

    session = RFIDSession(
        session_type=session_type,
        reader_id=reader_id,
        operator_id=operator.id,
        patron_id=patron_id,
        inventory_audit_id=inventory_audit_id,
        target_location=target_location,
    )
    db.add(session)
    await db.flush()

    logger.info(f"Created RFID session {session.id} of type {session_type.value}")
    return session


async def end_session(db: AsyncSession, session_id: int) -> RFIDSession:
    result = await db.execute(select(RFIDSession).where(RFIDSession.id == session_id))
    session = result.scalar_one_or_none()
    if not session:
        raise ResourceNotFoundError(code=ErrorCode.RESOURCE_NOT_FOUND, message="Session not found")

    if not session.is_active:
        raise BusinessLogicError(code=ErrorCode.INVALID_STATE, message="Session is already ended")

    session.is_active = False
    session.ended_at = utc_now()

    logger.info(f"Ended RFID session {session_id}")
    return session


async def record_scan(
    db: AsyncSession,
    session_id: int,
    tag_id: str,
    signal_strength: Optional[float] = None,
    antenna_id: Optional[int] = None,
    found_at_location: Optional[str] = None,
) -> RFIDScan:
    # Get session
    session_result = await db.execute(
        select(RFIDSession).where(RFIDSession.id == session_id).with_for_update()
    )
    session = session_result.scalar_one_or_none()
    if not session:
        raise ResourceNotFoundError(code=ErrorCode.RESOURCE_NOT_FOUND, message="Session not found")

    if not session.is_active:
        raise BusinessLogicError(code=ErrorCode.INVALID_STATE, message="Session is not active")

    # Try to resolve tag
    tag_data = await resolve_tag_to_item(db, tag_id)

    scan = RFIDScan(
        session_id=session_id,
        tag_id=tag_id.upper(),
        signal_strength=signal_strength,
        antenna_id=antenna_id,
        found_at_location=found_at_location,
    )

    if tag_data:
        tag, copy, catalog_item = tag_data
        scan.rfid_tag_id = tag.id
        scan.item_barcode = tag.item_barcode
        scan.item_title = catalog_item.title if catalog_item else None
        scan.expected_location = copy.location

        # Check if misplaced
        if found_at_location and copy.location:
            scan.is_misplaced = found_at_location.lower() != copy.location.lower()

        # Update tag read stats
        tag.last_read_at = utc_now()
        tag.read_count += 1

    db.add(scan)
    session.tags_scanned += 1

    return scan
