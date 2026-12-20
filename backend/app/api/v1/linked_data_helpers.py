# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Content negotiation helpers shared by the linked data route modules."""

import json
from typing import Any, Optional

from fastapi import Response
from fastapi.responses import JSONResponse


# ============================================================================
# Content Negotiation Helpers
# ============================================================================


def get_preferred_format(accept: Optional[str] = None) -> str:
    if not accept:
        return "json"

    accept_lower = accept.lower()

    if "application/ld+json" in accept_lower:
        return "jsonld"
    elif "text/turtle" in accept_lower:
        return "turtle"
    elif "application/n-triples" in accept_lower:
        return "ntriples"
    elif "application/rdf+xml" in accept_lower:
        return "rdfxml"
    else:
        return "json"


def create_linked_data_response(
    data: Any,
    format: str,
    status_code: int = 200,
) -> Response:
    if format == "jsonld":
        return JSONResponse(
            content=data,
            status_code=status_code,
            media_type="application/ld+json",
            headers={"Content-Type": "application/ld+json; charset=utf-8"},
        )
    elif format == "turtle":
        return Response(
            content=data if isinstance(data, str) else json.dumps(data),
            status_code=status_code,
            media_type="text/turtle",
            headers={"Content-Type": "text/turtle; charset=utf-8"},
        )
    else:
        return JSONResponse(content=data, status_code=status_code)
