# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""
Reports API.
Circulation statistics and analytics.
"""

from app.core.logging import get_logger

logger = get_logger(__name__)

from fastapi import APIRouter, Depends

from ...models.user import User
from .dependencies import require_staff
from .reports_circulation_routes import router as circulation_router
from .reports_analytics_routes import router as analytics_router
from .reports_dashboard_routes import router as dashboard_router

router = APIRouter(prefix="/reports", tags=["reports"])


@router.get("")
async def reports_index(
    current_user: User = Depends(require_staff),
):
    """List available reports."""
    return {
        "available_reports": [
            {"name": "Daily Circulation", "path": "/reports/circulation/daily"},
            {"name": "Overdue Items", "path": "/reports/overdue-items"},
            {"name": "Popular Items", "path": "/reports/popular-items"},
            {"name": "Hold Queue", "path": "/reports/hold-queue"},
            {"name": "Fine Collection", "path": "/reports/fine-collection"},
            {"name": "Circulation Trends", "path": "/reports/circulation-trends"},
            {"name": "Inventory Summary", "path": "/reports/inventory-summary"},
        ]
    }


# Included after the index route so every path registers in the same order as before.
router.include_router(circulation_router)
router.include_router(analytics_router)
router.include_router(dashboard_router)
