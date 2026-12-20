# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Inventory condition-transition rules and barcode generation, shared by the inventory route modules."""

import uuid

from fastapi import HTTPException, status

from ...core.branding import branding
from ...models.inventory import (
    ItemCondition,
)


# Valid condition transitions (from -> allowed to states)
# WITHDRAWN is a terminal state - items cannot be un-withdrawn
# Repairs (DAMAGED -> better condition) require the repair endpoint
VALID_CONDITION_TRANSITIONS: dict[ItemCondition, set[ItemCondition]] = {
    ItemCondition.NEW: {
        ItemCondition.GOOD,
        ItemCondition.FAIR,
        ItemCondition.POOR,
        ItemCondition.DAMAGED,
        ItemCondition.WITHDRAWN,
    },
    ItemCondition.GOOD: {
        ItemCondition.FAIR,
        ItemCondition.POOR,
        ItemCondition.DAMAGED,
        ItemCondition.WITHDRAWN,
    },
    ItemCondition.FAIR: {
        ItemCondition.POOR,
        ItemCondition.DAMAGED,
        ItemCondition.WITHDRAWN,
    },
    ItemCondition.POOR: {
        ItemCondition.DAMAGED,
        ItemCondition.WITHDRAWN,
    },
    ItemCondition.DAMAGED: {
        ItemCondition.WITHDRAWN,
    },
    ItemCondition.WITHDRAWN: set(),  # Terminal state - no transitions allowed
}

# Repair transitions (only via dedicated repair endpoint)
REPAIR_TRANSITIONS: dict[ItemCondition, set[ItemCondition]] = {
    ItemCondition.DAMAGED: {ItemCondition.GOOD, ItemCondition.FAIR, ItemCondition.POOR},
    ItemCondition.POOR: {ItemCondition.GOOD, ItemCondition.FAIR},
    ItemCondition.FAIR: {ItemCondition.GOOD},
}


def validate_condition_transition(
    current: ItemCondition, new: ItemCondition, allow_repair: bool = False
) -> None:
    # ItemCopy.condition is a String(50) column, so `current` arrives as a bare
    # str from the DB; coerce both ends to the enum so the .value formatting in
    # the error branches below does not blow up on an invalid transition.
    current = ItemCondition(current)
    new = ItemCondition(new)
    if current == new:
        return  # No change is always valid

    allowed = VALID_CONDITION_TRANSITIONS.get(current, set())

    # Check if this is a repair transition
    if new in REPAIR_TRANSITIONS.get(current, set()):
        if not allow_repair:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Condition improvement from {current.value} to {new.value} requires the repair endpoint",
            )
        return  # Repair transition is allowed

    if new not in allowed:
        if current == ItemCondition.WITHDRAWN:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot change condition of withdrawn items",
            )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid condition transition from {current.value} to {new.value}",
        )


def generate_barcode() -> str:
    return f"{branding.CARD_PREFIX}-{uuid.uuid4().hex[:8].upper()}"
