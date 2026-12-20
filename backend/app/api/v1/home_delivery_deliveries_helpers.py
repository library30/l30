# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Delivery and route response builders shared by the home delivery route modules."""

from ...models.home_delivery import (
    Delivery,
    DeliveryRoute,
)
from ...schemas.home_delivery import (
    DeliveryDetailResponse,
    DeliveryFeedbackResponse,
    DeliveryItemResponse,
    DeliveryResponse,
    DeliveryRouteDetailResponse,
    DeliveryRouteResponse,
)


# ============================================================================
# Helper Functions
# ============================================================================


def _build_delivery_response(delivery: Delivery) -> DeliveryResponse:
    from sqlalchemy import inspect as sa_inspect

    patron = delivery.enrollment.patron if delivery.enrollment else None
    route = delivery.route

    # Check if feedback is loaded without triggering lazy load
    insp = sa_inspect(delivery)
    has_feedback = False
    if "feedback" in insp.dict:
        has_feedback = delivery.feedback is not None

    return DeliveryResponse(
        id=delivery.id,
        enrollment_id=delivery.enrollment_id,
        patron_id=patron.id if patron else None,
        patron_name=patron.full_name if patron else None,
        patron_library_card=patron.library_card if patron else None,
        route_id=delivery.route_id,
        route_name=route.name if route else None,
        route_order=delivery.route_order,
        status=delivery.status,
        scheduled_date=delivery.scheduled_date,
        scheduled_time_start=delivery.scheduled_time_start,
        scheduled_time_end=delivery.scheduled_time_end,
        delivery_address=delivery.delivery_address,
        delivery_instructions=delivery.delivery_instructions,
        packed_at=delivery.packed_at,
        out_for_delivery_at=delivery.out_for_delivery_at,
        delivered_at=delivery.delivered_at,
        delivery_failed_at=delivery.delivery_failed_at,
        failure_reason=delivery.failure_reason,
        reschedule_date=delivery.reschedule_date,
        pickup_requested=delivery.pickup_requested,
        picked_up_at=delivery.picked_up_at,
        items_count=delivery.items_count or 0,
        items_delivered=delivery.items_delivered or 0,
        items_picked_up=delivery.items_picked_up or 0,
        staff_notes=delivery.staff_notes,
        patron_notes=delivery.patron_notes,
        volunteer_notes=delivery.volunteer_notes,
        has_feedback=has_feedback,
        created_at=delivery.created_at,
    )


def _build_delivery_detail_response(delivery: Delivery) -> DeliveryDetailResponse:
    base = _build_delivery_response(delivery)

    items = (
        [DeliveryItemResponse.model_validate(item) for item in delivery.items]
        if delivery.items
        else []
    )
    feedback = None
    if delivery.feedback:
        feedback = DeliveryFeedbackResponse.model_validate(delivery.feedback)

    return DeliveryDetailResponse(**base.model_dump(), items=items, feedback=feedback)


def _build_route_response(route: DeliveryRoute) -> DeliveryRouteResponse:
    volunteer_name = None
    if route.volunteer and route.volunteer.user:
        volunteer_name = route.volunteer.user.full_name

    return DeliveryRouteResponse(
        id=route.id,
        name=route.name,
        date=route.date,
        status=route.status,
        volunteer_id=route.volunteer_id,
        volunteer_name=volunteer_name,
        estimated_duration_minutes=route.estimated_duration_minutes,
        estimated_distance_miles=route.estimated_distance_miles,
        optimized_order=route.optimized_order or [],
        planned_start_time=route.planned_start_time,
        planned_end_time=route.planned_end_time,
        actual_start_time=route.actual_start_time,
        actual_end_time=route.actual_end_time,
        total_stops=route.total_stops,
        completed_stops=route.completed_stops,
        total_items=route.total_items,
        notes=route.notes,
        created_by_id=route.created_by_id,
        created_at=route.created_at,
    )


def _build_route_detail_response(route: DeliveryRoute) -> DeliveryRouteDetailResponse:
    base = _build_route_response(route)

    deliveries = []
    if route.deliveries:
        for d in sorted(route.deliveries, key=lambda x: x.route_order or 0):
            deliveries.append(_build_delivery_response(d))

    return DeliveryRouteDetailResponse(**base.model_dump(), deliveries=deliveries)
