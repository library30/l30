# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Every API route must be reachable at its own path.

A route such as GET /equipment/{equipment_id} registered ahead of
GET /equipment/alerts matches "alerts" first, so /alerts is never served:
FastAPI 422s on the int parse, or the other handler's auth answers 401.
Give int path params a :int convertor, or register literal paths first.
"""

import re

from fastapi.routing import APIRoute
from starlette.routing import Match

from app.main import app

_SAMPLE = {
    "int": "7",
    "float": "1.5",
    "path": "a/b",
    "uuid": "00000000-0000-0000-0000-000000000000",
}

# (method, path) -> why it is allowed to be unreachable
_ALLOWED = {
    ("GET", "/api/v1/health"): "duplicate registration; health.health_check serves it",
    ("GET", "/uploads/{file_path:path}"): "the /uploads StaticFiles mount serves these files",
}


def _sample_url(path: str) -> str:
    return re.sub(
        r"\{([^}:]+)(?::([^}]+))?\}",
        lambda m: _SAMPLE.get(m.group(2) or "str", "sample"),
        path,
    )


def _first_match(method: str, url: str):
    scope = {
        "type": "http",
        "path": url,
        "method": method,
        "root_path": "",
        "path_params": {},
        "query_string": b"",
        "headers": [],
    }
    for route in app.router.routes:
        if route.matches(scope)[0] == Match.FULL:
            return route
    return None


def test_every_api_route_is_reachable_at_its_own_path():
    shadowed = []
    for route in app.router.routes:
        if not isinstance(route, APIRoute):
            continue
        for method in sorted(route.methods):
            if (method, route.path) in _ALLOWED:
                continue
            hit = _first_match(method, _sample_url(route.path))
            if hit is not route:
                shadowed.append(f"{method} {route.path} -> {getattr(hit, 'path', hit)}")
    assert shadowed == [], "unreachable routes:\n" + "\n".join(sorted(shadowed))
