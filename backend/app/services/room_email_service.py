# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Room reservation and waitlist emails."""

from datetime import datetime
from ..core.config import get_settings
from ..core.email import COLORS, send_email
from ..core.frontend_routes import routes
from ..models.room import (
    ReservationStatus,
    Room,
    RoomReservation,
    RoomWaitlist,
)
from ..models.user import User

settings = get_settings()


# ============================================================================
# Email Functions
# ============================================================================


async def send_waitlist_notification(
    waitlist_entry: RoomWaitlist,
    room: Room,
    patron: User,
    available_start_time: datetime,
    available_end_time: datetime,
) -> bool:
    if not patron.email:
        return False

    start_formatted = available_start_time.strftime("%A, %B %d, %Y at %I:%M %p")
    end_formatted = available_end_time.strftime("%I:%M %p")
    name = patron.first_name

    html = f"""
    <div style="font-family: Arial, sans-serif; max-width: 600px; margin: 0 auto;">
        <h2 style="color: {COLORS["heading"]};">Great News! A Room Became Available</h2>
        <p>Hi {name},</p>
        <p>The {room.name} has become available during a time you're interested in!</p>

        <div style="background-color: #D4EDDA; padding: 20px; border-radius: 8px; margin: 20px 0;">
            <h3 style="color: #155724; margin-top: 0;">{room.name}</h3>
            <table style="width: 100%;">
                <tr>
                    <td style="padding: 10px 0; font-weight: bold; color: #155724;">Date & Time:</td>
                    <td style="padding: 10px 0; color: #155724;">{start_formatted} - {end_formatted}</td>
                </tr>
                <tr>
                    <td style="padding: 10px 0; font-weight: bold; color: #155724;">Capacity:</td>
                    <td style="padding: 10px 0; color: #155724;">{room.capacity} people</td>
                </tr>
            </table>
        </div>

        <p style="color: {COLORS["body"]};">
            This slot will only be held for a short time, so book quickly to secure it!
        </p>

        <p style="text-align: center; margin: 30px 0;">
            <a href="{routes.url(settings.frontend_url, routes.room_book, id=room.id)}?start={available_start_time.isoformat()}&end={available_end_time.isoformat()}"
               style="background-color: {COLORS["button"]}; color: white; padding: 12px 30px;
                      text-decoration: none; border-radius: 5px; display: inline-block;">
                Book This Time Slot
            </a>
        </p>

        <hr style="border: none; border-top: 1px solid {COLORS["divider"]}; margin: 30px 0;">
        <p style="color: {COLORS["text_light"]}; font-size: 12px;">
            {settings.app_name}<br>
            This is an automated notification. Please do not reply to this email.
        </p>
    </div>
    """

    return await send_email(patron.email, f"Room Available: {room.name}", html)


async def send_reservation_confirmation(
    reservation: RoomReservation,
    room: Room,
    patron: User | None = None,
) -> bool:
    email = reservation.contact_email or (patron.email if patron else None)
    if not email:
        return False

    name = reservation.contact_name or (patron.first_name if patron else "Guest")
    start_formatted = reservation.start_time.strftime("%A, %B %d, %Y at %I:%M %p")
    end_formatted = reservation.end_time.strftime("%I:%M %p")

    equipment_section = ""
    if reservation.equipment_requested:
        equipment_list = ", ".join(reservation.equipment_requested)
        equipment_section = f"""
        <tr>
            <td style="padding: 10px 0; font-weight: bold; color: {COLORS["heading"]};">Equipment:</td>
            <td style="padding: 10px 0; color: {COLORS["body"]};">{equipment_list}</td>
        </tr>"""

    status_message = ""
    if reservation.status == ReservationStatus.pending:
        status_message = """
        <p style="background-color: #FFF3CD; padding: 15px; border-radius: 5px; color: #856404;">
            <strong>Note:</strong> Your reservation is pending approval. You will receive another
            email once it has been reviewed by staff.
        </p>"""
    else:
        status_message = """
        <p style="background-color: #D4EDDA; padding: 15px; border-radius: 5px; color: #155724;">
            <strong>Confirmed!</strong> Your reservation has been automatically approved.
            Please remember to check in when you arrive.
        </p>"""

    html = f"""
    <div style="font-family: Arial, sans-serif; max-width: 600px; margin: 0 auto;">
        <h2 style="color: {COLORS["heading"]};">Room Reservation {
        "Request Received" if reservation.status == ReservationStatus.pending else "Confirmed"
    }</h2>
        <p>Hi {name},</p>
        <p>Thank you for your room reservation at {settings.app_name}.</p>

        {status_message}

        <div style="background-color: #F0EDE8; padding: 20px; border-radius: 8px; margin: 20px 0;">
            <h3 style="color: {COLORS["heading"]}; margin-top: 0;">{room.name}</h3>
            <table style="width: 100%;">
                <tr>
                    <td style="padding: 10px 0; font-weight: bold; color: {
        COLORS["heading"]
    };">Date & Time:</td>
                    <td style="padding: 10px 0; color: {COLORS["body"]};">{start_formatted} - {
        end_formatted
    }</td>
                </tr>
                <tr>
                    <td style="padding: 10px 0; font-weight: bold; color: {
        COLORS["heading"]
    };">Room:</td>
                    <td style="padding: 10px 0; color: {COLORS["body"]};">{room.name} (Capacity: {
        room.capacity
    })</td>
                </tr>
                {equipment_section}
                <tr>
                    <td style="padding: 10px 0; font-weight: bold; color: {
        COLORS["heading"]
    };">Attendees:</td>
                    <td style="padding: 10px 0; color: {COLORS["body"]};">{
        reservation.attendee_count
    }</td>
                </tr>
            </table>
        </div>

        <p style="color: {COLORS["body"]};">
            <strong>Important:</strong> Please check in at the front desk or kiosk within 15 minutes
            of your reservation start time. Reservations not checked in may be released to other patrons.
        </p>

        <p style="text-align: center; margin: 30px 0;">
            <a href="{routes.url(settings.frontend_url, routes.rooms_my_reservations)}"
               style="background-color: {COLORS["button"]}; color: white; padding: 12px 30px;
                      text-decoration: none; border-radius: 5px; display: inline-block;">
                View My Reservations
            </a>
        </p>

        <hr style="border: none; border-top: 1px solid {COLORS["divider"]}; margin: 30px 0;">
        <p style="color: {COLORS["text_light"]}; font-size: 12px;">
            {settings.app_name}<br>
            This is an automated notification. Please do not reply to this email.
        </p>
    </div>
    """

    subject = f"Room Reservation {'Request' if reservation.status == ReservationStatus.pending else 'Confirmation'}: {room.name}"
    return await send_email(email, subject, html)


async def send_reservation_reminder(
    reservation: RoomReservation,
    room: Room,
    patron: User | None = None,
) -> bool:
    email = reservation.contact_email or (patron.email if patron else None)
    if not email:
        return False

    name = reservation.contact_name or (patron.first_name if patron else "Guest")
    start_formatted = reservation.start_time.strftime("%A, %B %d, %Y at %I:%M %p")

    html = f"""
    <div style="font-family: Arial, sans-serif; max-width: 600px; margin: 0 auto;">
        <h2 style="color: {COLORS["heading"]};">Reservation Reminder</h2>
        <p>Hi {name},</p>
        <p>This is a friendly reminder about your upcoming room reservation.</p>

        <div style="background-color: #F0EDE8; padding: 20px; border-radius: 8px; margin: 20px 0;">
            <h3 style="color: {COLORS["heading"]}; margin-top: 0;">{room.name}</h3>
            <p style="font-size: 18px; color: {COLORS["body"]};">
                <strong>{start_formatted}</strong>
            </p>
        </div>

        <p style="color: {COLORS["body"]};">
            <strong>Remember:</strong> Please check in at the front desk or kiosk within 15 minutes
            of your reservation start time to avoid your reservation being released.
        </p>

        <p style="text-align: center; margin: 30px 0;">
            <a href="{routes.url(settings.frontend_url, routes.rooms_my_reservations)}"
               style="background-color: {COLORS["button"]}; color: white; padding: 12px 30px;
                      text-decoration: none; border-radius: 5px; display: inline-block;">
                View Reservation
            </a>
        </p>

        <hr style="border: none; border-top: 1px solid {COLORS["divider"]}; margin: 30px 0;">
        <p style="color: {COLORS["text_light"]}; font-size: 12px;">
            {settings.app_name}<br>
            Need to cancel? Visit your reservations page or contact us.
        </p>
    </div>
    """

    return await send_email(email, f"Reminder: Room Reservation Tomorrow - {room.name}", html)


async def send_approval_notification(
    reservation: RoomReservation,
    room: Room,
    approved: bool,
    reason: str | None = None,
    patron: User | None = None,
) -> bool:
    email = reservation.contact_email or (patron.email if patron else None)
    if not email:
        return False

    name = reservation.contact_name or (patron.first_name if patron else "Guest")
    start_formatted = reservation.start_time.strftime("%A, %B %d, %Y at %I:%M %p")

    if approved:
        status_section = """
        <div style="background-color: #D4EDDA; padding: 20px; border-radius: 8px; margin: 20px 0;">
            <h3 style="color: #155724; margin-top: 0;">✓ Reservation Approved!</h3>
            <p style="color: #155724; margin-bottom: 0;">
                Your room reservation has been approved. You're all set!
            </p>
        </div>"""
        subject = f"Reservation Approved: {room.name} - {start_formatted}"
    else:
        reason_text = f"<p><strong>Reason:</strong> {reason}</p>" if reason else ""
        status_section = f"""
        <div style="background-color: #F8D7DA; padding: 20px; border-radius: 8px; margin: 20px 0;">
            <h3 style="color: #721C24; margin-top: 0;">Reservation Not Approved</h3>
            <p style="color: #721C24;">
                We're sorry, but your room reservation request could not be approved at this time.
            </p>
            {reason_text}
        </div>"""
        subject = f"Reservation Update: {room.name}"

    html = f"""
    <div style="font-family: Arial, sans-serif; max-width: 600px; margin: 0 auto;">
        <h2 style="color: {COLORS["heading"]};">Room Reservation Update</h2>
        <p>Hi {name},</p>

        {status_section}

        <div style="background-color: #F0EDE8; padding: 20px; border-radius: 8px; margin: 20px 0;">
            <h3 style="color: {COLORS["heading"]}; margin-top: 0;">{room.name}</h3>
            <p style="color: {COLORS["body"]};">
                <strong>{start_formatted}</strong>
            </p>
        </div>

        <p style="text-align: center; margin: 30px 0;">
            <a href="{routes.url(settings.frontend_url, routes.rooms)}"
               style="background-color: {COLORS["button"]}; color: white; padding: 12px 30px;
                      text-decoration: none; border-radius: 5px; display: inline-block;">
                Browse Rooms
            </a>
        </p>

        <hr style="border: none; border-top: 1px solid {COLORS["divider"]}; margin: 30px 0;">
        <p style="color: {COLORS["text_light"]}; font-size: 12px;">
            {settings.app_name}<br>
            Questions? Contact us for assistance.
        </p>
    </div>
    """

    return await send_email(email, subject, html)


async def send_cancellation_notification(
    reservation: RoomReservation,
    room: Room,
    cancelled_by_staff: bool = False,
    reason: str | None = None,
    patron: User | None = None,
) -> bool:
    email = reservation.contact_email or (patron.email if patron else None)
    if not email:
        return False

    name = reservation.contact_name or (patron.first_name if patron else "Guest")
    start_formatted = reservation.start_time.strftime("%A, %B %d, %Y at %I:%M %p")

    if cancelled_by_staff:
        intro = "Your room reservation has been cancelled by library staff."
        reason_section = f"<p><strong>Reason:</strong> {reason}</p>" if reason else ""
    else:
        intro = "Your room reservation has been cancelled as requested."
        reason_section = ""

    html = f"""
    <div style="font-family: Arial, sans-serif; max-width: 600px; margin: 0 auto;">
        <h2 style="color: {COLORS["heading"]};">Reservation Cancelled</h2>
        <p>Hi {name},</p>
        <p>{intro}</p>
        {reason_section}

        <div style="background-color: #F0EDE8; padding: 20px; border-radius: 8px; margin: 20px 0;">
            <h3 style="color: {COLORS["heading"]}; margin-top: 0;">{room.name}</h3>
            <p style="color: {COLORS["body"]};">
                <strong>{start_formatted}</strong>
            </p>
        </div>

        <p style="text-align: center; margin: 30px 0;">
            <a href="{routes.url(settings.frontend_url, routes.rooms)}"
               style="background-color: {COLORS["button"]}; color: white; padding: 12px 30px;
                      text-decoration: none; border-radius: 5px; display: inline-block;">
                Book Another Room
            </a>
        </p>

        <hr style="border: none; border-top: 1px solid {COLORS["divider"]}; margin: 30px 0;">
        <p style="color: {COLORS["text_light"]}; font-size: 12px;">
            {settings.app_name}
        </p>
    </div>
    """

    return await send_email(email, f"Reservation Cancelled: {room.name}", html)
