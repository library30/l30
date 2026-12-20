# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Room reservation service. Callers import from here; the code lives in the room_*_service modules this file re-exports."""

from app.services.room_core_service import (
    NO_SHOW_GRACE_MINUTES,
    REMINDER_HOURS_BEFORE,
    check_room_availability,
    count_patron_room_bookings_last_30_days,
    create_recurring_reservations,
    create_reservation,
    get_conflicting_reservations,
    validate_reservation_rules,
)
from app.services.room_reservation_service import (
    approve_reservation,
    cancel_reservation,
    check_in_reservation,
    reject_reservation,
)
from app.services.room_waitlist_service import (
    add_to_waitlist,
    expire_old_waitlist_entries,
    get_active_waitlist,
    get_waitlist_position,
    notify_waitlist_if_available,
)
from app.services.room_schedule_service import (
    complete_finished_reservations,
    get_popular_times,
    get_room_availability_slots,
    get_room_utilization_stats,
    get_upcoming_reminders,
    process_no_shows,
)
from app.services.room_email_service import (
    send_approval_notification,
    send_cancellation_notification,
    send_reservation_confirmation,
    send_reservation_reminder,
    send_waitlist_notification,
)

__all__ = [
    "NO_SHOW_GRACE_MINUTES",
    "REMINDER_HOURS_BEFORE",
    "check_room_availability",
    "count_patron_room_bookings_last_30_days",
    "create_recurring_reservations",
    "create_reservation",
    "get_conflicting_reservations",
    "validate_reservation_rules",
    "approve_reservation",
    "cancel_reservation",
    "check_in_reservation",
    "reject_reservation",
    "add_to_waitlist",
    "expire_old_waitlist_entries",
    "get_active_waitlist",
    "get_waitlist_position",
    "notify_waitlist_if_available",
    "complete_finished_reservations",
    "get_popular_times",
    "get_room_availability_slots",
    "get_room_utilization_stats",
    "get_upcoming_reminders",
    "process_no_shows",
    "send_approval_notification",
    "send_cancellation_notification",
    "send_reservation_confirmation",
    "send_reservation_reminder",
    "send_waitlist_notification",
]
