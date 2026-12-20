# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Equipment report routes."""

from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from ...core.database import get_db
from ...models.equipment import (
    EquipmentType,
)
from ...models.user import User
from ...schemas.equipment import (
    EquipmentReportSummary,
    EquipmentDemandAnalytics,
    EquipmentUtilizationReport,
    PatronEquipmentHistory,
    PopularEquipmentReport,
)
from ...services import equipment_reports_service as reports

from .dependencies import require_staff

router = APIRouter()


# ============================================================================
# Equipment Reports Endpoints
# ============================================================================


@router.get("/reports/summary", response_model=EquipmentReportSummary)
async def get_equipment_summary_report(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Get equipment summary statistics. Staff only."""
    summary = await reports.get_equipment_summary(db)
    return EquipmentReportSummary(**summary)


@router.get("/reports/utilization", response_model=list[EquipmentUtilizationReport])
async def get_utilization_report(
    start_date: Optional[date] = Query(None),
    end_date: Optional[date] = Query(None),
    equipment_type: Optional[EquipmentType] = Query(None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Get equipment utilization report. Staff only."""
    data = await reports.get_utilization_report(
        db=db,
        start_date=start_date,
        end_date=end_date,
        equipment_type=equipment_type,
    )
    return [EquipmentUtilizationReport(**item) for item in data]


@router.get("/reports/popular", response_model=list[PopularEquipmentReport])
async def get_popular_equipment_report(
    limit: int = Query(20, ge=1, le=100),
    start_date: Optional[date] = Query(None),
    end_date: Optional[date] = Query(None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Get popular equipment report. Staff only."""
    data = await reports.get_popular_equipment(
        db=db,
        limit=limit,
        start_date=start_date,
        end_date=end_date,
    )
    return [PopularEquipmentReport(**item) for item in data]


@router.get("/reports/demand-analytics", response_model=list[EquipmentDemandAnalytics])
async def get_demand_analytics_report(
    lookback_days: int = Query(90, ge=7, le=365),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Get demand analytics and suggested device expansion quantities. Staff only."""
    data = await reports.get_demand_analytics(db=db, lookback_days=lookback_days)
    return [EquipmentDemandAnalytics(**item) for item in data]


@router.get("/reports/condition-trends")
async def get_condition_trends_report(
    months: int = Query(6, ge=1, le=24),
    equipment_id: Optional[int] = Query(None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Get equipment condition trends. Staff only."""
    return await reports.get_condition_trends(
        db=db,
        months=months,
        equipment_id=equipment_id,
    )


@router.get("/reports/by-type")
async def get_equipment_by_type_report(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Get equipment statistics by type. Staff only."""
    return await reports.get_equipment_by_type(db)


@router.get("/reports/overdue")
async def get_overdue_equipment_report(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Get overdue equipment report. Staff only."""
    return await reports.get_overdue_equipment_report(db)


@router.get("/reports/maintenance")
async def get_maintenance_report(
    start_date: Optional[date] = Query(None),
    end_date: Optional[date] = Query(None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Get maintenance statistics report. Staff only."""
    return await reports.get_maintenance_report(
        db=db,
        start_date=start_date,
        end_date=end_date,
    )


@router.get("/reports/patron/{patron_id}", response_model=PatronEquipmentHistory)
async def get_patron_equipment_report(
    patron_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Get patron equipment history. Staff only."""
    data = await reports.get_patron_equipment_history(db, patron_id)
    if not data:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Patron not found")
    return PatronEquipmentHistory(**data)


@router.get("/reports/dashboard")
async def get_equipment_dashboard(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Get equipment dashboard metrics. Staff only."""
    return await reports.get_dashboard_metrics(db)
