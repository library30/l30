# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Current-volunteer lookup shared by the volunteer route modules."""

from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ...models.user import User
from ...models.volunteer import (
    Volunteer,
)
from ...services.volunteer_service import (
    VolunteerProfileService,
)


async def _get_current_volunteer(
    current_user: User,
    db: AsyncSession,
) -> Optional[Volunteer]:
    volunteer = await VolunteerProfileService.get_volunteer_by_user(
        db=db,
        user_id=current_user.id,
    )
    if not volunteer:
        return None
    result = await db.execute(select(Volunteer).where(Volunteer.id == volunteer.id))
    return result.scalar_one_or_none()
