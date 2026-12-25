"""Pydantic schemas for snapshot-based itinerary PDF export fallback."""

from decimal import Decimal
from typing import List, Optional

from pydantic import BaseModel, Field


class ExportStopSnapshot(BaseModel):
    day_number: int = Field(default=1, ge=1, le=60)
    order_index: int = Field(default=1, ge=0)
    time_range: Optional[str] = Field(default=None, max_length=80)
    place_name: str = Field(..., min_length=1, max_length=255)
    address: Optional[str] = Field(default=None, max_length=400)
    category: Optional[str] = Field(default=None, max_length=64)
    cost_text: Optional[str] = Field(default=None, max_length=80)
    estimated_cost: Optional[Decimal] = Field(default=None, ge=0)
    transit_mode: Optional[str] = Field(default=None, max_length=64)
    transit_distance_km: Optional[float] = Field(default=None, ge=0)
    transit_duration_minutes: Optional[int] = Field(default=None, ge=0)
    transit_cost: Optional[Decimal] = Field(default=None, ge=0)
    lat: Optional[float] = None
    lng: Optional[float] = None
    note: Optional[str] = Field(default=None, max_length=1000)
    change_reason: Optional[str] = Field(default=None, max_length=500)
    status: Optional[str] = Field(default=None, max_length=64)
    dishes: List[str] = Field(default_factory=list)


class ExportDayThemeSnapshot(BaseModel):
    day: int = Field(..., ge=1, le=60)
    theme: str = Field(..., min_length=1, max_length=255)


class ExportPdfSnapshotRequest(BaseModel):
    title: Optional[str] = Field(default=None, max_length=255)
    description: Optional[str] = Field(default=None, max_length=1000)
    destination: Optional[str] = Field(default=None, max_length=255)
    scope: Optional[str] = Field(default=None, max_length=64)
    start_date: Optional[str] = Field(default=None, max_length=64)
    end_date: Optional[str] = Field(default=None, max_length=64)
    duration: Optional[str] = Field(default=None, max_length=80)
    version_label: Optional[str] = Field(default=None, max_length=120)
    status_label: Optional[str] = Field(default=None, max_length=64)
    target_budget: Optional[str] = Field(default=None, max_length=120)
    member_names: List[str] = Field(default_factory=list)
    day_themes: List[ExportDayThemeSnapshot] = Field(default_factory=list)
    stops: List[ExportStopSnapshot] = Field(default_factory=list)
