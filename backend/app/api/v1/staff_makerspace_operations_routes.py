# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Staff makerspace operations routes: consumables inventory, safety incidents, maintenance."""

from app.core.logging import get_logger
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from ...core.database import get_db
from ...core.pagination_config import PaginationDefaults
from ...core.rate_limit import limiter
from ...models.makerspace import (
    MakerspaceIncidentSeverity,
    MaintenanceType,
    MaintenanceStatus,
)
from ...models.user import User
from ...schemas.makerspace import (
    ConsumableCreate,
    ConsumableUpdate,
    ConsumableResponse,
    ConsumableStockAdjustment,
    SafetyIncidentCreate,
    SafetyIncidentUpdate,
    SafetyIncidentResponse,
    SafetyIncidentResolve,
    MaintenanceCreate,
    MaintenanceResponse,
    MaintenanceWithDetails,
    MaintenanceComplete,
    StaffConsumableListResponse,
    StaffIncidentListResponse,
    StaffIncidentListItem,
    StaffMaintenanceListResponse,
    StaffMaintenanceListItem,
)
from ...services.makerspace_service import (
    ConsumableService,
    SafetyIncidentService,
    MaintenanceService,
)
from .dependencies import require_staff

logger = get_logger(__name__)

router = APIRouter()


# =============================================================================
# Consumables Inventory
# =============================================================================


@router.get("/consumables", response_model=StaffConsumableListResponse)
@limiter.limit("60/minute")
async def list_consumables(
    request: Request,
    category: str | None = Query(None),
    material_type: str | None = Query(None),
    low_stock_only: bool = Query(False),
    is_active: bool | None = Query(None),
    page: int = Query(1, ge=1),
    per_page: int = Query(
        PaginationDefaults.DEFAULT_PAGE_SIZE, ge=1, le=PaginationDefaults.MAX_PAGE_SIZE
    ),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
) -> StaffConsumableListResponse:
    """List all consumables."""
    consumables, total = await ConsumableService.get_all(
        db,
        category=category,
        material_type=material_type,
        is_active=is_active,
        low_stock_only=low_stock_only,
        page=page,
        per_page=per_page,
    )

    return StaffConsumableListResponse(
        items=[ConsumableResponse.model_validate(c) for c in consumables],
        total=total,
        page=page,
        per_page=per_page,
    )


@router.get("/consumables/low-stock", response_model=list[ConsumableResponse])
@limiter.limit("60/minute")
async def get_low_stock(
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Get all consumables at or below reorder threshold."""
    consumables = await ConsumableService.get_low_stock_items(db)
    return [ConsumableResponse.model_validate(c) for c in consumables]


@router.post("/consumables", response_model=ConsumableResponse, status_code=status.HTTP_201_CREATED)
@limiter.limit("30/minute")
async def create_consumable(
    request: Request,
    consumable_data: ConsumableCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Create a new consumable item."""
    consumable = await ConsumableService.create(db, data=consumable_data.model_dump())
    logger.info(f"Consumable created: {consumable.name} by user {current_user.id}")
    return ConsumableResponse.model_validate(consumable)


@router.put("/consumables/{consumable_id}", response_model=ConsumableResponse)
@limiter.limit("30/minute")
async def update_consumable(
    request: Request,
    consumable_id: int,
    consumable_data: ConsumableUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Update a consumable item."""
    consumable = await ConsumableService.get_by_id(db, consumable_id)
    if not consumable:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Consumable not found")

    consumable = await ConsumableService.update(
        db, consumable, data=consumable_data.model_dump(exclude_unset=True)
    )
    logger.info(f"Consumable updated: {consumable.name} by user {current_user.id}")
    return ConsumableResponse.model_validate(consumable)


@router.post("/consumables/{consumable_id}/adjust-stock", response_model=ConsumableResponse)
@limiter.limit("30/minute")
async def adjust_consumable_stock(
    request: Request,
    consumable_id: int,
    adjustment: ConsumableStockAdjustment,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Adjust consumable stock level."""
    consumable = await ConsumableService.get_by_id(db, consumable_id)
    if not consumable:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Consumable not found")

    try:
        consumable = await ConsumableService.adjust_stock(
            db, consumable, adjustment.quantity, adjustment.reason
        )
        logger.info(
            f"Stock adjusted for {consumable.name}: {adjustment.quantity} by user {current_user.id}"
        )
        return ConsumableResponse.model_validate(consumable)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)) from e


# =============================================================================
# Safety Incidents
# =============================================================================


@router.get("/incidents", response_model=StaffIncidentListResponse)
@limiter.limit("60/minute")
async def list_incidents(
    request: Request,
    resource_id: int | None = Query(None),
    severity: MakerspaceIncidentSeverity | None = Query(None),
    is_resolved: bool | None = Query(None),
    start_date: date | None = Query(None),
    end_date: date | None = Query(None),
    page: int = Query(1, ge=1),
    per_page: int = Query(
        PaginationDefaults.DEFAULT_PAGE_SIZE, ge=1, le=PaginationDefaults.MAX_PAGE_SIZE
    ),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
) -> StaffIncidentListResponse:
    """List safety incidents."""
    incidents, total = await SafetyIncidentService.get_incidents(
        db,
        resource_id=resource_id,
        severity=severity,
        is_resolved=is_resolved,
        start_date=start_date,
        end_date=end_date,
        page=page,
        per_page=per_page,
    )

    items = []
    for incident in incidents:
        i_data = SafetyIncidentResponse.model_validate(incident).model_dump()
        i_data["resource_name"] = incident.resource.name if incident.resource else None
        items.append(StaffIncidentListItem(**i_data))

    return StaffIncidentListResponse(items=items, total=total, page=page, per_page=per_page)


@router.post(
    "/incidents", response_model=SafetyIncidentResponse, status_code=status.HTTP_201_CREATED
)
@limiter.limit("30/minute")
async def create_incident(
    request: Request,
    incident_data: SafetyIncidentCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Report a safety incident."""
    incident = await SafetyIncidentService.create(
        db, reported_by_id=current_user.id, data=incident_data.model_dump()
    )
    logger.warning(f"Safety incident {incident.incident_number} reported by user {current_user.id}")
    return SafetyIncidentResponse.model_validate(incident)


@router.put("/incidents/{incident_id}", response_model=SafetyIncidentResponse)
@limiter.limit("30/minute")
async def update_incident(
    request: Request,
    incident_id: int,
    incident_data: SafetyIncidentUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Update a safety incident."""
    incident = await SafetyIncidentService.get_by_id(db, incident_id)
    if not incident:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Incident not found")

    incident = await SafetyIncidentService.update(
        db, incident, data=incident_data.model_dump(exclude_unset=True)
    )
    return SafetyIncidentResponse.model_validate(incident)


@router.post("/incidents/{incident_id}/resolve")
@limiter.limit("30/minute")
async def resolve_incident(
    request: Request,
    incident_id: int,
    resolution: SafetyIncidentResolve,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Resolve a safety incident."""
    incident = await SafetyIncidentService.get_by_id(db, incident_id)
    if not incident:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Incident not found")

    await SafetyIncidentService.resolve(db, incident, current_user.id, resolution.resolution_notes)
    logger.info(f"Incident {incident.incident_number} resolved by user {current_user.id}")
    return {"message": "Incident resolved"}


# =============================================================================
# Maintenance
# =============================================================================


@router.get("/maintenance", response_model=StaffMaintenanceListResponse)
@limiter.limit("60/minute")
async def list_maintenance(
    request: Request,
    resource_id: int | None = Query(None),
    maintenance_type: MaintenanceType | None = Query(None),
    status: MaintenanceStatus | None = Query(None),
    start_date: date | None = Query(None),
    end_date: date | None = Query(None),
    page: int = Query(1, ge=1),
    per_page: int = Query(
        PaginationDefaults.DEFAULT_PAGE_SIZE, ge=1, le=PaginationDefaults.MAX_PAGE_SIZE
    ),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
) -> StaffMaintenanceListResponse:
    """List maintenance records."""
    records, total = await MaintenanceService.get_maintenance_records(
        db,
        resource_id=resource_id,
        maintenance_type=maintenance_type,
        status=status,
        start_date=start_date,
        end_date=end_date,
        page=page,
        per_page=per_page,
    )

    items = []
    for m in records:
        m_data = MaintenanceResponse.model_validate(m).model_dump()
        m_data["resource_name"] = m.resource.name if m.resource else None
        items.append(StaffMaintenanceListItem(**m_data))

    return StaffMaintenanceListResponse(items=items, total=total, page=page, per_page=per_page)


@router.get("/maintenance/overdue", response_model=list[MaintenanceWithDetails])
@limiter.limit("60/minute")
async def get_overdue_maintenance(
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Get all overdue maintenance tasks."""
    records = await MaintenanceService.get_overdue(db)

    results = []
    for m in records:
        m_dict = MaintenanceResponse.model_validate(m).model_dump()
        m_dict["resource_name"] = m.resource.name if m.resource else None
        results.append(MaintenanceWithDetails(**m_dict))

    return results


@router.get("/maintenance/upcoming", response_model=list[MaintenanceWithDetails])
@limiter.limit("60/minute")
async def get_upcoming_maintenance(
    request: Request,
    days: int = Query(7, ge=1, le=30),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Get maintenance tasks scheduled within N days."""
    records = await MaintenanceService.get_upcoming(db, days)

    results = []
    for m in records:
        m_dict = MaintenanceResponse.model_validate(m).model_dump()
        m_dict["resource_name"] = m.resource.name if m.resource else None
        results.append(MaintenanceWithDetails(**m_dict))

    return results


@router.post(
    "/maintenance", response_model=MaintenanceResponse, status_code=status.HTTP_201_CREATED
)
@limiter.limit("30/minute")
async def schedule_maintenance(
    request: Request,
    maintenance_data: MaintenanceCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Schedule a maintenance task."""
    maintenance = await MaintenanceService.schedule(
        db, scheduled_by_id=current_user.id, data=maintenance_data.model_dump()
    )
    logger.info(
        f"Maintenance scheduled for resource {maintenance.resource_id} by user {current_user.id}"
    )
    return MaintenanceResponse.model_validate(maintenance)


@router.post("/maintenance/{maintenance_id}/start", response_model=MaintenanceResponse)
@limiter.limit("30/minute")
async def start_maintenance(
    request: Request,
    maintenance_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Start a maintenance task."""
    maintenance = await MaintenanceService.get_by_id(db, maintenance_id)
    if not maintenance:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Maintenance record not found"
        )

    try:
        maintenance = await MaintenanceService.start(db, maintenance, current_user.id)
        logger.info(f"Maintenance {maintenance_id} started by user {current_user.id}")
        return MaintenanceResponse.model_validate(maintenance)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)) from e


@router.post("/maintenance/{maintenance_id}/complete", response_model=MaintenanceResponse)
@limiter.limit("30/minute")
async def complete_maintenance(
    request: Request,
    maintenance_id: int,
    completion: MaintenanceComplete,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Complete a maintenance task."""
    maintenance = await MaintenanceService.get_by_id(db, maintenance_id)
    if not maintenance:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Maintenance record not found"
        )

    try:
        maintenance = await MaintenanceService.complete(
            db,
            maintenance,
            findings=completion.findings,
            parts_replaced=completion.parts_replaced,
            parts_cost=completion.parts_cost,
            labor_hours=completion.labor_hours,
            next_maintenance_date=completion.next_maintenance_date,
            notes=completion.notes,
        )
        logger.info(f"Maintenance {maintenance_id} completed by user {current_user.id}")
        return MaintenanceResponse.model_validate(maintenance)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)) from e
