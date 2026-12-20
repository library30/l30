# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Callers import from here; the code lives in the rfid_*_service modules re-exported below."""

from app.services.rfid_sip2_service import (
    RFIDReaderManager,
    SIP2Client,
)
from app.services.rfid_core_service import (
    create_session,
    deactivate_tag,
    end_session,
    get_reader,
    get_tag_by_barcode,
    get_tag_by_id,
    program_tag,
    record_scan,
    resolve_tag_to_item,
    update_tag_security,
)
from app.services.rfid_batch_service import (
    batch_checkin,
    batch_checkout,
)
from app.services.rfid_security_service import (
    get_rfid_dashboard_stats,
    get_unresolved_alerts,
    handle_security_alert,
    resolve_security_alert,
    update_reader_heartbeat,
)
from app.services.rfid_inventory_service import (
    find_missing_items,
    get_shelf_read_results,
    process_inventory_scan,
    start_inventory_session,
    start_shelf_read_session,
)
from app.core.datetime_utils import utc_now  # noqa: F401 (callers use this module's utc_now)

__all__ = [
    "RFIDReaderManager",
    "SIP2Client",
    "create_session",
    "deactivate_tag",
    "end_session",
    "get_reader",
    "get_tag_by_barcode",
    "get_tag_by_id",
    "program_tag",
    "record_scan",
    "resolve_tag_to_item",
    "update_tag_security",
    "batch_checkin",
    "batch_checkout",
    "get_rfid_dashboard_stats",
    "get_unresolved_alerts",
    "handle_security_alert",
    "resolve_security_alert",
    "update_reader_heartbeat",
    "find_missing_items",
    "get_shelf_read_results",
    "process_inventory_scan",
    "start_inventory_session",
    "start_shelf_read_session",
]
