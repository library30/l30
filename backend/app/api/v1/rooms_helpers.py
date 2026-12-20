# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Room response builder shared by the rooms route modules."""

from ...core.content_i18n import translated
from ...models.room import (
    Room,
)
from ...schemas.room import (
    RoomResponse,
)


def _room_response(room: Room, lang: str | None = None) -> RoomResponse:
    resp = RoomResponse.model_validate(room)
    if lang:
        resp.name = translated(room, "name", lang)
        resp.description = translated(room, "description", lang)
    return resp
