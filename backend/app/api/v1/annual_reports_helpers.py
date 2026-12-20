# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Status/money helpers and request/response schemas shared by the annual report route modules."""

from decimal import Decimal
from typing import List, Optional

from pydantic import BaseModel, Field


def _status_str(s) -> str:
    return s.value if hasattr(s, "value") else str(s) if s else "draft"


def _money(value) -> float:
    """Quantize a money value to cents and return it as a JSON number.

    JSONB finance breakdowns are display values read as numbers by the
    exporters/frontend; storing ``float(Decimal)`` directly can drift pennies on
    large budgets, so quantize to two decimal places before the float cast.
    """
    return float(Decimal(str(value)).quantize(Decimal("0.01")))


# ==========================================
# Schema Classes
# ==========================================


class AnnualReportBase(BaseModel):
    fiscal_year: int = Field(..., ge=2000, le=2099)
    state_code: str = Field(..., min_length=2, max_length=2)
    library_name: str = Field(..., min_length=1)
    library_id: Optional[str] = None


class AnnualReportCreate(AnnualReportBase):
    pass


class AnnualReportResponse(AnnualReportBase):
    id: int
    status: str
    is_validated: bool
    total_checkouts: Optional[int]
    total_registered_patrons: Optional[int]
    total_programs_offered: Optional[int]
    generated_at: str
    last_modified_at: Optional[str] = None


class ReportListItem(BaseModel):
    id: int
    fiscal_year: int
    state_code: str
    library_name: str
    status: str
    is_validated: bool
    generated_at: str
    submitted_to_state_at: Optional[str] = None


class ReportListResponse(BaseModel):
    reports: List[ReportListItem]
    count: int
