# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Equipment lending service.

Callers import from here. The operations live in the equipment_*_service
modules this file re-exports.
"""

from app.services.equipment_core_service import (
    create_equipment,
    get_equipment,
    get_equipment_by_barcode,
    list_equipment,
    update_equipment,
    retire_equipment,
    get_or_create_agreement,
    sign_agreement,
    check_patron_agreement,
    revoke_agreement,
)
from app.services.equipment_checkout_service import (
    checkout_equipment,
    return_equipment,
    return_equipment_by_barcode,
    report_equipment_lost,
    report_equipment_damaged,
    renew_equipment_checkout,
    get_patron_equipment_checkouts,
)
from app.services.equipment_reservation_service import (
    create_reservation,
    cancel_reservation,
    get_equipment_reservations,
    get_patron_reservations,
)
from app.services.equipment_maintenance_service import (
    schedule_maintenance,
    start_maintenance,
    complete_maintenance,
    get_maintenance_history,
    get_due_maintenance,
    get_active_alerts,
    acknowledge_alert,
    resolve_alert,
    create_overdue_alerts,
)

__all__ = [
    "create_equipment",
    "get_equipment",
    "get_equipment_by_barcode",
    "list_equipment",
    "update_equipment",
    "retire_equipment",
    "get_or_create_agreement",
    "sign_agreement",
    "check_patron_agreement",
    "revoke_agreement",
    "checkout_equipment",
    "return_equipment",
    "return_equipment_by_barcode",
    "report_equipment_lost",
    "report_equipment_damaged",
    "renew_equipment_checkout",
    "get_patron_equipment_checkouts",
    "create_reservation",
    "cancel_reservation",
    "get_equipment_reservations",
    "get_patron_reservations",
    "schedule_maintenance",
    "start_maintenance",
    "complete_maintenance",
    "get_maintenance_history",
    "get_due_maintenance",
    "get_active_alerts",
    "acknowledge_alert",
    "resolve_alert",
    "create_overdue_alerts",
]
