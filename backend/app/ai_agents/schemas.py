"""Tier-1 strict Pydantic schemas and deterministic macro budget helpers (TASK-209)."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal, ROUND_DOWN, ROUND_HALF_UP
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.ai_agents.state import (
    BudgetBreakdownDTO,
    DailyThemeDTO,
    PlaceStopDTO,
    TransitInfoDTO,
)
from app.models.enums import BudgetTier, EventScope, StopCategory, TimeSlot

_THOUSAND = Decimal("1000")


def _round_thousand(amount: Decimal) -> Decimal:
    """Round VND amounts to the nearest 1,000 VND (falling back to integer for tiny budgets)."""
    if amount <= Decimal("0"):
        return Decimal("0")
    if amount < _THOUSAND:
        return amount.quantize(Decimal("1"), rounding=ROUND_DOWN)
    return (amount / _THOUSAND).quantize(Decimal("1"), rounding=ROUND_HALF_UP) * _THOUSAND


def classify_budget_tier(daily_land_per_person: Decimal) -> BudgetTier:
    """Classify per-person daily land budget (VND) into standard TripMate BudgetTier."""
    if daily_land_per_person < Decimal("700000"):
        return BudgetTier.BUDGET
    if daily_land_per_person <= Decimal("2000000"):
        return BudgetTier.MODERATE
    return BudgetTier.LUXURY


def build_budget_breakdown(
    total_budget: Decimal,
    scope: EventScope,
    transit_mode: Literal["FLIGHT", "TRAIN", "INTERCITY_BUS", "NONE"] = "FLIGHT",
    is_transit_prebooked: bool = False,
    intercity_transit_override: Optional[Decimal] = None,
) -> BudgetBreakdownDTO:
    """Build a deterministic two-tier BudgetBreakdownDTO matching the Spending Plan Matrix.

    Vacation (unbooked FLIGHT): 30% intercity transit (within 25-35%); remaining Land Budget
    allocated as 32% accommodation, 32% dining, 18% attractions, 10% local transport, 8% buffer.
    Vacation (unbooked TRAIN/INTERCITY_BUS): 14% intercity transit (within 10-18%).
    Day Hangout: 0 intercity transit, 0 accommodation, 52% dining, 33% attractions,
    10% local transport, 5% contingency buffer.
    """
    if total_budget < Decimal("0"):
        raise ValueError("total_budget cannot be negative.")

    if scope == EventScope.DAY_HANGOUT or is_transit_prebooked or transit_mode == "NONE":
        intercity = Decimal("0")
        effective_prebooked = True if (scope == EventScope.DAY_HANGOUT or is_transit_prebooked) else False
    elif intercity_transit_override is not None:
        if intercity_transit_override < Decimal("0") or intercity_transit_override > total_budget:
            raise ValueError("intercity_transit_override must be between 0 and total_budget.")
        intercity = intercity_transit_override
        effective_prebooked = False
    elif transit_mode == "FLIGHT":
        intercity = _round_thousand(total_budget * Decimal("0.30"))
        effective_prebooked = False
    else:
        # TRAIN or INTERCITY_BUS (10-18% band -> 14% midpoint)
        intercity = _round_thousand(total_budget * Decimal("0.14"))
        effective_prebooked = False

    land_budget = total_budget - intercity

    if scope == EventScope.DAY_HANGOUT:
        accommodation = Decimal("0")
        dining = _round_thousand(land_budget * Decimal("0.52"))
        attraction = _round_thousand(land_budget * Decimal("0.33"))
        local_transport = _round_thousand(land_budget * Decimal("0.10"))
    else:
        accommodation = _round_thousand(land_budget * Decimal("0.32"))
        dining = _round_thousand(land_budget * Decimal("0.32"))
        attraction = _round_thousand(land_budget * Decimal("0.18"))
        local_transport = _round_thousand(land_budget * Decimal("0.10"))

    allocated_without_buffer = accommodation + dining + attraction + local_transport
    if allocated_without_buffer > land_budget:
        # Scale down proportionally if rounding tiny budgets pushed sum over land_budget
        excess = allocated_without_buffer - land_budget
        if dining >= excess:
            dining -= excess
        elif accommodation >= excess:
            accommodation -= excess
        else:
            dining = Decimal("0")
            accommodation = Decimal("0")
            attraction = Decimal("0")
            local_transport = Decimal("0")
        allocated_without_buffer = accommodation + dining + attraction + local_transport

    contingency = land_budget - allocated_without_buffer

    return BudgetBreakdownDTO(
        total_budget=total_budget,
        is_transit_prebooked=effective_prebooked,
        intercity_transit_budget=intercity,
        land_budget=land_budget,
        accommodation_budget=accommodation,
        dining_budget=dining,
        attraction_budget=attraction,
        local_transport_budget=local_transport,
        contingency_buffer=contingency,
    )


class MacroDraftOutput(BaseModel):
    """Tier-1 strict Pydantic schema enforced on Phase 1 Macro Planning LLM output."""

    model_config = ConfigDict(from_attributes=True)

    duration_days: int = Field(..., ge=1, le=30)
    scope: EventScope
    budget_tier: BudgetTier
    title: Optional[str] = Field(
        default=None,
        max_length=200,
        description="Concise Vietnamese direction title for Phần 1 · Hướng đi tổng thể (no '(AI Draft)' suffix).",
    )
    summary: str = Field(..., min_length=1, max_length=1000)
    transit_info: TransitInfoDTO
    budget_breakdown: BudgetBreakdownDTO
    daily_themes: List[DailyThemeDTO] = Field(..., min_length=1)
    assumptions: List[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_macro_invariants(self) -> MacroDraftOutput:
        """Enforce day sequence, Day Hangout constraints, and flight transit budget bands."""
        if len(self.daily_themes) != self.duration_days:
            raise ValueError(
                f"daily_themes count ({len(self.daily_themes)}) must equal "
                f"duration_days ({self.duration_days})."
            )
        expected_days = list(range(1, self.duration_days + 1))
        actual_days = [item.day for item in self.daily_themes]
        if actual_days != expected_days:
            raise ValueError(
                f"daily_themes day numbers must be consecutive {expected_days}, got {actual_days}."
            )

        if self.scope == EventScope.DAY_HANGOUT:
            if self.duration_days != 1:
                raise ValueError("DAY_HANGOUT scope must have duration_days == 1.")
            if self.budget_breakdown.accommodation_budget != Decimal("0"):
                raise ValueError("DAY_HANGOUT scope must have accommodation_budget == 0.")
            if self.budget_breakdown.intercity_transit_budget != Decimal("0"):
                raise ValueError("DAY_HANGOUT scope must have intercity_transit_budget == 0.")

        if (
            self.scope == EventScope.VACATION
            and not self.transit_info.is_prebooked
            and self.transit_info.transit_mode == "FLIGHT"
            and self.budget_breakdown.total_budget > Decimal("0")
        ):
            flight_ratio = (
                self.budget_breakdown.intercity_transit_budget
                / self.budget_breakdown.total_budget
            )
            if flight_ratio < Decimal("0.25") or flight_ratio > Decimal("0.35"):
                raise ValueError(
                    "Unbooked FLIGHT intercity_transit_budget must be between 25% and 35% "
                    f"of total_budget (got {float(flight_ratio) * 100:.1f}%)."
                )

        return self

    def to_macro_roadmap_dicts(self) -> List[Dict[str, Any]]:
        """Serialize daily themes for `Plan.macro_roadmap` and `macro-lock` extraction."""
        return [theme.model_dump(mode="json") for theme in self.daily_themes]


class NextStopCurationOutput(BaseModel):
    """Tier-1 strict Pydantic schema for progressive per-PlanStop curation (Issues 55, 74)."""

    model_config = ConfigDict(from_attributes=True)

    summary: str = Field(..., min_length=1, max_length=1000)
    stop: PlaceStopDTO
    departure_start_time: Optional[datetime] = Field(
        default=None,
        description=(
            "Explicit '+07:00' local departure timestamp for Mốc #1 (intercity TRANSPORT leg) "
            "ONLY when `intercity_departure_route` is present on Day 1 with 0 existing stops."
        ),
    )
    departure_note: Optional[str] = Field(
        default=None,
        max_length=500,
        description="Optional concise Vietnamese note for the intercity departure milestone (Mốc #1).",
    )
    is_day_complete: bool = False
    is_itinerary_complete: bool = False
    over_budget_warning: Optional[str] = None


class RecommendedDishInputSchema(BaseModel):
    """Lean LLM tool-input schema for a recommended dish."""

    dish_name: str = Field(..., min_length=1, max_length=255)
    estimated_price: float = Field(default=0.0, ge=0)
    tags: List[str] = Field(default_factory=list)
    dietary_match: bool = True


class CandidateOptionInputSchema(BaseModel):
    """Lean LLM tool-input schema for a votable candidate option (omits backend-managed vote fields)."""

    candidate_id: Optional[str] = None
    place_name: str = Field(..., min_length=1, max_length=255)
    place_ref_id: str = Field(..., min_length=1, max_length=255)
    category: StopCategory
    address: Optional[str] = None
    lat: Optional[float] = None
    lng: Optional[float] = None
    estimated_cost: Optional[float] = Field(default=None, ge=0)
    distance_km: Optional[float] = Field(default=None, ge=0)
    description: Optional[str] = None
    start_time: Optional[datetime] = None
    end_time: Optional[datetime] = None
    duration_minutes: Optional[int] = Field(default=None, gt=0)


class BackupOptionInputSchema(BaseModel):
    """Lean LLM tool-input schema for a nearby backup venue."""

    option_index: int = Field(default=2, ge=2)
    place_name: str = Field(..., min_length=1, max_length=255)
    place_ref_id: str = Field(..., min_length=1, max_length=255)
    category: StopCategory
    address: Optional[str] = None
    lat: Optional[float] = None
    lng: Optional[float] = None
    estimated_cost: float = Field(default=0.0, ge=0)
    distance_km: float = Field(default=0.0, ge=0)
    reason: Optional[str] = None


class StopInputSchema(BaseModel):
    """Lean LLM tool-input schema for `commit_next_stop` (omits backend-overwritten fields)."""

    day_number: int = Field(..., ge=1)
    stop_date: date
    time_slot: TimeSlot
    start_time: datetime
    end_time: datetime
    duration_minutes: int = Field(..., ge=5)
    slot_title: Optional[str] = Field(default=None, max_length=120)
    place_name: str = Field(..., min_length=1, max_length=255)
    place_ref_id: str = Field(..., min_length=1, max_length=255)
    address: str = Field(..., min_length=1, max_length=500)
    category: StopCategory
    lat: float = Field(..., ge=-90, le=90)
    lng: float = Field(..., ge=-180, le=180)
    estimated_cost: float = Field(default=0.0, ge=0)
    recommended_dishes: List[RecommendedDishInputSchema] = Field(default_factory=list)
    candidate_options: List[CandidateOptionInputSchema] = Field(default_factory=list)
    backup_options: List[BackupOptionInputSchema] = Field(default_factory=list)
    note: Optional[str] = Field(default=None, max_length=500)


class NextStopInputSchema(BaseModel):
    """Lean JSON Schema wrapper for `commit_next_stop` tool definition."""

    summary: str = Field(..., min_length=1, max_length=1000)
    stop: StopInputSchema
    departure_start_time: Optional[datetime] = None
    departure_note: Optional[str] = Field(default=None, max_length=500)
    is_day_complete: bool = False
    is_itinerary_complete: bool = False
    over_budget_warning: Optional[str] = None
