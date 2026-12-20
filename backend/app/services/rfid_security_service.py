# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""RFID security gate alerts, reader heartbeat, and dashboard statistics."""

from app.core.logging import get_logger
from typing import Optional
from sqlalchemy import func, Integer, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from ..core.error_codes import ErrorCode
from ..core.exceptions import (
    BusinessLogicError,
    ResourceNotFoundError,
)
from ..models.rfid import (
    RFIDReader,
    RFIDReaderStatus,
    RFIDTag,
    RFIDSession,
    RFIDScan,
    SecurityAlert,
    SecurityAlertType,
)
from ..models.user import User
from app.core.datetime_utils import utc_now
from app.services.rfid_core_service import get_reader, resolve_tag_to_item

logger = get_logger(__name__)


# ============ Security Gate Integration ============


async def handle_security_alert(
    db: AsyncSession,
    reader_id: int,
    tag_id: Optional[str],
    signal_strength: Optional[float] = None,
) -> SecurityAlert:
    reader = await get_reader(db, reader_id)

    # Try to resolve tag
    item_barcode = None
    item_title = None
    alert_type = SecurityAlertType.UNAUTHORIZED_EXIT

    if tag_id:
        tag_data = await resolve_tag_to_item(db, tag_id)
        if tag_data:
            tag, copy, catalog_item = tag_data
            item_barcode = copy.barcode
            item_title = catalog_item.title if catalog_item else None

            # Check if tag should have triggered alert
            if not tag.security_bit:
                # Tag is desensitized but triggered alert - might be false alarm
                alert_type = SecurityAlertType.INVALID_TAG
        else:
            alert_type = SecurityAlertType.INVALID_TAG
    else:
        alert_type = SecurityAlertType.MISSING_TAG

    alert = SecurityAlert(
        reader_id=reader_id,
        alert_type=alert_type,
        tag_id=tag_id,
        item_barcode=item_barcode,
        item_title=item_title,
        description=f"Security alert at {reader.location or reader.name}",
        signal_strength=signal_strength,
    )
    db.add(alert)
    await db.flush()

    logger.warning(
        f"Security alert {alert.id}: {alert_type.value} at {reader.name} - "
        f"Tag: {tag_id}, Item: {item_barcode}"
    )

    return alert


async def resolve_security_alert(
    db: AsyncSession,
    alert_id: int,
    user: User,
    resolution_notes: str,
) -> SecurityAlert:
    result = await db.execute(select(SecurityAlert).where(SecurityAlert.id == alert_id))
    alert = result.scalar_one_or_none()
    if not alert:
        raise ResourceNotFoundError(
            code=ErrorCode.RESOURCE_NOT_FOUND, message="Security alert not found"
        )

    if alert.is_resolved:
        raise BusinessLogicError(code=ErrorCode.INVALID_STATE, message="Alert is already resolved")

    alert.is_resolved = True
    alert.resolved_at = utc_now()
    alert.resolved_by_id = user.id
    alert.resolution_notes = resolution_notes

    logger.info(f"Resolved security alert {alert_id}: {resolution_notes}")
    return alert


async def get_unresolved_alerts(
    db: AsyncSession,
    reader_id: Optional[int] = None,
    limit: int = 50,
) -> list[SecurityAlert]:
    query = select(SecurityAlert).where(SecurityAlert.is_resolved == False)

    if reader_id:
        query = query.where(SecurityAlert.reader_id == reader_id)

    query = query.order_by(SecurityAlert.created_at.desc()).limit(limit)

    result = await db.execute(query.options(selectinload(SecurityAlert.reader)))
    return list(result.scalars().all())


# ============ Reader Health & Statistics ============


async def update_reader_heartbeat(
    db: AsyncSession,
    reader_id: int,
    status: RFIDReaderStatus = RFIDReaderStatus.ONLINE,
    error: Optional[str] = None,
) -> RFIDReader:
    reader = await get_reader(db, reader_id)
    reader.last_heartbeat = utc_now()
    reader.status = status
    if error:
        reader.last_error = error
    elif status == RFIDReaderStatus.ONLINE:
        reader.last_error = None
    return reader


async def get_rfid_dashboard_stats(db: AsyncSession) -> dict:
    # Reader stats
    reader_result = await db.execute(
        select(
            func.count(RFIDReader.id).label("total"),
            func.sum(func.cast(RFIDReader.status == RFIDReaderStatus.ONLINE, Integer)).label(
                "online"
            ),
            func.sum(func.cast(RFIDReader.status == RFIDReaderStatus.OFFLINE, Integer)).label(
                "offline"
            ),
            func.sum(func.cast(RFIDReader.status == RFIDReaderStatus.ERROR, Integer)).label(
                "error"
            ),
        ).where(RFIDReader.is_active == True)
    )
    reader_stats = reader_result.one()

    # Tag stats
    tag_result = await db.execute(
        select(
            func.count(RFIDTag.id).label("total"),
            func.sum(func.cast(RFIDTag.is_active == True, Integer)).label("active"),
        )
    )
    tag_stats = tag_result.one()

    # Today's stats
    today_start = utc_now().replace(hour=0, minute=0, second=0, microsecond=0)

    session_result = await db.execute(
        select(func.count(RFIDSession.id)).where(RFIDSession.started_at >= today_start)
    )
    sessions_today = session_result.scalar() or 0

    scan_result = await db.execute(
        select(func.count(RFIDScan.id)).where(
            RFIDScan.scanned_at >= today_start, RFIDScan.processed == True
        )
    )
    items_processed_today = scan_result.scalar() or 0

    # Alert stats
    alert_today_result = await db.execute(
        select(func.count(SecurityAlert.id)).where(SecurityAlert.created_at >= today_start)
    )
    alerts_today = alert_today_result.scalar() or 0

    unresolved_result = await db.execute(
        select(func.count(SecurityAlert.id)).where(SecurityAlert.is_resolved == False)
    )
    unresolved_alerts = unresolved_result.scalar() or 0

    # Recent sessions
    recent_sessions_result = await db.execute(
        select(RFIDSession)
        .order_by(RFIDSession.started_at.desc())
        .limit(5)
        .options(
            selectinload(RFIDSession.reader),
            selectinload(RFIDSession.operator),
        )
    )
    recent_sessions = recent_sessions_result.scalars().all()

    # Recent alerts
    recent_alerts = await get_unresolved_alerts(db, limit=5)

    return {
        "total_readers": reader_stats.total or 0,
        "readers_online": reader_stats.online or 0,
        "readers_offline": reader_stats.offline or 0,
        "readers_error": reader_stats.error or 0,
        "total_tags": tag_stats.total or 0,
        "active_tags": tag_stats.active or 0,
        "total_sessions_today": sessions_today,
        "items_processed_today": items_processed_today,
        "security_alerts_today": alerts_today,
        "unresolved_alerts": unresolved_alerts,
        "recent_sessions": recent_sessions,
        "recent_alerts": recent_alerts,
    }
