# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Home delivery routes: delivery route management."""

from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload, selectinload

from ...core.database import get_db
from ...core.shortcuts import get_or_404
from ...models.home_delivery import (
    Delivery,
    DeliveryRoute,
    DeliveryVolunteer,
    HomeDeliveryEnrollment,
    RouteStatus,
)
from ...models.user import User
from ...schemas.home_delivery import (
    DeliveryRouteCreate,
    DeliveryRouteDetailResponse,
    DeliveryRouteListResponse,
    DeliveryRouteOptimizeRequest,
    DeliveryRouteReorderRequest,
    DeliveryRouteResponse,
    DeliveryRouteStatusUpdate,
    DeliveryRouteUpdate,
)
from ...services.home_delivery_service import (
    DeliveryRouteService,
)
from .dependencies import require_staff
from .home_delivery_deliveries_helpers import _build_route_detail_response, _build_route_response

router = APIRouter()


# ============================================================================
# Route Management
# ============================================================================


@router.post(
    "/staff/routes", response_model=DeliveryRouteResponse, status_code=status.HTTP_201_CREATED
)
async def create_route(
    data: DeliveryRouteCreate,
    staff_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """Create a new delivery route."""
    route = await DeliveryRouteService.create_route(
        db=db,
        name=data.name,
        date=data.date,
        created_by_id=staff_user.id,
        volunteer_id=data.volunteer_id,
        planned_start_time=data.planned_start_time,
        planned_end_time=data.planned_end_time,
        notes=data.notes,
    )

    return _build_route_response(route)


@router.get("/staff/routes", response_model=DeliveryRouteListResponse)
async def list_routes(
    status: Optional[RouteStatus] = Query(None),
    volunteer_id: Optional[int] = Query(None),
    date_from: Optional[date] = Query(None),
    date_to: Optional[date] = Query(None),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    staff_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """List all delivery routes."""
    query = select(DeliveryRoute).options(
        joinedload(DeliveryRoute.volunteer).joinedload(DeliveryVolunteer.user)
    )
    count_query = select(func.count(DeliveryRoute.id))

    if status:
        query = query.where(DeliveryRoute.status == status)
        count_query = count_query.where(DeliveryRoute.status == status)

    if volunteer_id:
        query = query.where(DeliveryRoute.volunteer_id == volunteer_id)
        count_query = count_query.where(DeliveryRoute.volunteer_id == volunteer_id)

    if date_from:
        query = query.where(DeliveryRoute.date >= date_from)
        count_query = count_query.where(DeliveryRoute.date >= date_from)

    if date_to:
        query = query.where(DeliveryRoute.date <= date_to)
        count_query = count_query.where(DeliveryRoute.date <= date_to)

    total_result = await db.execute(count_query)
    total = total_result.scalar() or 0

    query = query.order_by(DeliveryRoute.date.desc()).limit(limit).offset(offset)
    result = await db.execute(query)
    routes = result.unique().scalars().all()

    return DeliveryRouteListResponse(
        routes=[_build_route_response(r) for r in routes], total=total, limit=limit, offset=offset
    )


@router.get("/staff/routes/{route_id}", response_model=DeliveryRouteDetailResponse)
async def get_route(
    route_id: int,
    staff_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """Get a specific route with deliveries."""
    result = await db.execute(
        select(DeliveryRoute)
        .options(
            joinedload(DeliveryRoute.volunteer).joinedload(DeliveryVolunteer.user),
            selectinload(DeliveryRoute.deliveries)
            .joinedload(Delivery.enrollment)
            .joinedload(HomeDeliveryEnrollment.patron),
        )
        .where(DeliveryRoute.id == route_id)
    )
    route = result.scalar_one_or_none()

    if not route:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Route not found")

    return _build_route_detail_response(route)


@router.patch("/staff/routes/{route_id}", response_model=DeliveryRouteResponse)
async def update_route(
    route_id: int,
    data: DeliveryRouteUpdate,
    staff_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """Update route details."""
    route = await get_or_404(db, DeliveryRoute, route_id, "Route not found")

    update_data = data.model_dump(exclude_unset=True)
    for key, value in update_data.items():
        setattr(route, key, value)

    await db.commit()

    # Reload with volunteer
    result = await db.execute(
        select(DeliveryRoute)
        .options(joinedload(DeliveryRoute.volunteer).joinedload(DeliveryVolunteer.user))
        .where(DeliveryRoute.id == route_id)
    )
    route = result.scalar_one()

    return _build_route_response(route)


@router.put("/staff/routes/{route_id}/order", response_model=DeliveryRouteResponse)
async def reorder_route_stops(
    route_id: int,
    data: DeliveryRouteReorderRequest,
    staff_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """Persist a manual stop order for a route.

    Accepts a complete permutation of the route current delivery IDs.
    Updates both optimized_order on the route and route_order on each
    assigned delivery so the on-reload sort fallback stays consistent.
    """
    result = await db.execute(
        select(DeliveryRoute)
        .options(selectinload(DeliveryRoute.deliveries))
        .where(DeliveryRoute.id == route_id)
    )
    route = result.scalar_one_or_none()
    if not route:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Route not found")

    actual_ids = {d.id for d in route.deliveries}
    requested_ids = set(data.optimized_order)

    if len(data.optimized_order) != len(requested_ids):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="optimized_order contains duplicate delivery IDs",
        )
    if requested_ids != actual_ids:
        missing = actual_ids - requested_ids
        extra = requested_ids - actual_ids
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "optimized_order must match the route stops exactly"
                f" (missing: {sorted(missing)}, extra: {sorted(extra)})"
            ),
        )

    order_index = {delivery_id: i + 1 for i, delivery_id in enumerate(data.optimized_order)}
    for delivery in route.deliveries:
        delivery.route_order = order_index[delivery.id]
    route.optimized_order = list(data.optimized_order)

    await db.commit()

    result = await db.execute(
        select(DeliveryRoute)
        .options(joinedload(DeliveryRoute.volunteer).joinedload(DeliveryVolunteer.user))
        .where(DeliveryRoute.id == route_id)
    )
    route = result.scalar_one()
    return _build_route_response(route)


@router.post("/staff/routes/{route_id}/assign-deliveries", response_model=DeliveryRouteResponse)
async def assign_deliveries_to_route(
    route_id: int,
    delivery_ids: list[int],
    staff_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """Assign deliveries to a route."""
    try:
        route = await DeliveryRouteService.assign_deliveries_to_route(
            db=db, route_id=route_id, delivery_ids=delivery_ids
        )

        # Reload with volunteer
        result = await db.execute(
            select(DeliveryRoute)
            .options(joinedload(DeliveryRoute.volunteer).joinedload(DeliveryVolunteer.user))
            .where(DeliveryRoute.id == route_id)
        )
        route = result.scalar_one()

        return _build_route_response(route)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)) from e


@router.post("/staff/routes/{route_id}/optimize", response_model=DeliveryRouteResponse)
async def optimize_route(
    route_id: int,
    data: Optional[DeliveryRouteOptimizeRequest] = None,
    staff_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """Optimize delivery order for a route."""
    try:
        route = await DeliveryRouteService.optimize_route(
            db=db, route_id=route_id, start_location=data.start_location if data else None
        )

        # Reload with volunteer
        result = await db.execute(
            select(DeliveryRoute)
            .options(joinedload(DeliveryRoute.volunteer).joinedload(DeliveryVolunteer.user))
            .where(DeliveryRoute.id == route_id)
        )
        route = result.scalar_one()

        return _build_route_response(route)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)) from e


@router.post("/staff/routes/{route_id}/status", response_model=DeliveryRouteResponse)
async def update_route_status(
    route_id: int,
    data: DeliveryRouteStatusUpdate,
    staff_user: User = Depends(require_staff),
    db: AsyncSession = Depends(get_db),
):
    """Update route status (start, complete, cancel)."""
    try:
        if data.status == RouteStatus.in_progress:
            route = await DeliveryRouteService.start_route(db=db, route_id=route_id)
        elif data.status == RouteStatus.completed:
            # Get route to find volunteer
            result = await db.execute(select(DeliveryRoute).where(DeliveryRoute.id == route_id))
            route = result.scalar_one_or_none()
            if not route:
                raise ValueError("Route not found")

            route = await DeliveryRouteService.complete_route(
                db=db, route_id=route_id, volunteer_id=route.volunteer_id or staff_user.id
            )
        else:
            route = await get_or_404(db, DeliveryRoute, route_id, "Route not found")

            route.status = data.status
            if data.actual_start_time:
                route.actual_start_time = data.actual_start_time
            if data.actual_end_time:
                route.actual_end_time = data.actual_end_time

            await db.commit()

        # Reload with volunteer
        result = await db.execute(
            select(DeliveryRoute)
            .options(joinedload(DeliveryRoute.volunteer).joinedload(DeliveryVolunteer.user))
            .where(DeliveryRoute.id == route_id)
        )
        route = result.scalar_one()

        return _build_route_response(route)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)) from e
