# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Public bookmobile schemas. Only the fields listed here ever leave the server."""

from datetime import date, time
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from app.schemas._base import StrictInputSchema

MAX_REPEAT_DAYS = 366


class PublicStop(BaseModel):
    id: int
    name: str
    address_line1: str | None = None
    city: str | None = None
    state: str | None = None
    zip_code: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    location_notes: str | None = None


class PublicNextVisit(BaseModel):
    visit_date: date
    start_time: time
    end_time: time


class PublicStopWithNext(PublicStop):
    next_visit: PublicNextVisit | None = None


class PublicBookmobile(BaseModel):
    id: int
    name: str
    phone: str | None = None
    stops: list[PublicStopWithNext]


class BookmobileListResponse(BaseModel):
    bookmobiles: list[PublicBookmobile]


class PublicVisit(BaseModel):
    id: int
    visit_date: date
    start_time: time
    end_time: time
    status: Literal["scheduled", "cancelled"]
    cancellation_reason: str | None = None
    stop: PublicStop
    bookmobile_id: int
    bookmobile_name: str


class ScheduleResponse(BaseModel):
    start: date
    end: date
    visits: list[PublicVisit]


# ---- Staff schemas ----


def _check_end_after_start(start: time | None, end: time | None) -> None:
    if start is not None and end is not None and end <= start:
        raise ValueError("end_time must be after start_time")


def _check_coordinate_pair(latitude: float | None, longitude: float | None) -> None:
    if (latitude is None) != (longitude is None):
        raise ValueError("latitude and longitude must be given together")


class StopCreate(StrictInputSchema):
    branch_id: int
    name: str = Field(min_length=1, max_length=200)
    address_line1: str | None = Field(default=None, max_length=255)
    city: str | None = Field(default=None, max_length=100)
    state: str | None = Field(default=None, min_length=2, max_length=2)
    zip_code: str | None = Field(default=None, max_length=10)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    location_notes: str | None = Field(default=None, max_length=255)
    is_active: bool = True
    display_order: int = 0

    @model_validator(mode="after")
    def _coordinates_together(self):
        _check_coordinate_pair(self.latitude, self.longitude)
        return self


class StopUpdate(StrictInputSchema):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    address_line1: str | None = Field(default=None, max_length=255)
    city: str | None = Field(default=None, max_length=100)
    state: str | None = Field(default=None, min_length=2, max_length=2)
    zip_code: str | None = Field(default=None, max_length=10)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    location_notes: str | None = Field(default=None, max_length=255)
    is_active: bool | None = None
    display_order: int | None = None

    @field_validator("name", "is_active", "display_order")
    @classmethod
    def _not_null(cls, value):
        if value is None:
            raise ValueError("cannot be null")
        return value

    @model_validator(mode="after")
    def _coordinates_together(self):
        _check_coordinate_pair(self.latitude, self.longitude)
        return self


class StaffStop(PublicStopWithNext):
    branch_id: int
    is_active: bool
    display_order: int
    needs_map_point: bool


class VisitCreate(StrictInputSchema):
    visit_date: date
    start_time: time
    end_time: time

    @model_validator(mode="after")
    def _end_after_start(self):
        _check_end_after_start(self.start_time, self.end_time)
        return self


class VisitRepeatCreate(StrictInputSchema):
    first_date: date
    last_date: date
    every_n_weeks: int = Field(ge=1, le=4)
    start_time: time
    end_time: time

    @model_validator(mode="after")
    def _valid_range(self):
        _check_end_after_start(self.start_time, self.end_time)
        span = (self.last_date - self.first_date).days
        if span < 0:
            raise ValueError("last_date must be on or after first_date")
        if span > MAX_REPEAT_DAYS:
            raise ValueError(f"last_date must be within {MAX_REPEAT_DAYS} days of first_date")
        return self


class VisitRepeatResult(BaseModel):
    created: int
    skipped: int


class VisitUpdate(StrictInputSchema):
    visit_date: date | None = None
    start_time: time | None = None
    end_time: time | None = None

    @model_validator(mode="after")
    def _end_after_start(self):
        _check_end_after_start(self.start_time, self.end_time)
        return self


class VisitCancel(StrictInputSchema):
    reason: str = Field(min_length=1, max_length=255)


class StaffVisit(BaseModel):
    id: int
    stop_id: int
    visit_date: date
    start_time: time
    end_time: time
    status: str
    cancellation_reason: str | None = None
    closure_reason: str | None = None
