# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Validation shared by the reading program log routes."""

from datetime import date

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ...core.shortcuts import get_or_404
from ...models.reading import (
    ReadingProgram,
    ReadingRegistration,
)
from ...models.user import User
from ...schemas.reading import (
    ReadingLogEntryCreate,
)
from .dependencies import is_staff_or_admin


async def _validate_log_entry_context(
    entry: "ReadingLogEntryCreate",
    db: AsyncSession,
    current_user: User,
) -> tuple["ReadingRegistration", "ReadingProgram"]:
    reg_result = await db.execute(
        select(ReadingRegistration).where(ReadingRegistration.id == entry.registration_id)
    )
    registration = reg_result.scalar_one_or_none()

    if not registration:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Registration not found")

    is_staff = is_staff_or_admin(current_user)
    if not is_staff and registration.user_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Can only log for your own registrations"
        )

    program = await get_or_404(db, ReadingProgram, registration.program_id, "Program not found")

    if not program.is_active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="This program is no longer active"
        )

    today = date.today()
    if today < program.start_date:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"This program hasn't started yet. Logging opens on {program.start_date.isoformat()}",
        )
    if today > program.end_date:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This program has ended and is no longer accepting reading logs",
        )

    return registration, program
