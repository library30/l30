# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Route inspection helpers for FastAPI regression tests."""


def registered_routes(app):
    """Yield registered paths and dependencies in matching order, including prefixes."""
    for route in app.routes:
        # Newer FastAPI keeps included routers nested. Older versions flatten them.
        contexts = getattr(route, "effective_route_contexts", None)
        if contexts is None:
            yield route
        else:
            yield from contexts()
