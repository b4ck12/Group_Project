"""Unit tests for TASK-209 Tier-1 Macro Planning schemas and budget breakdown matrices."""

from decimal import Decimal

from pydantic import ValidationError
import pytest

from app.ai_agents.schemas import (
    MacroDraftOutput,
    build_budget_breakdown,
    classify_budget_tier,
)
from app.ai_agents.state import (
    BudgetBreakdownDTO,
    DailyThemeDTO,
    TransitInfoDTO,
)
from app.models.enums import BudgetTier, EventScope
from app.schemas.consensus import RoadmapTheme


def _valid_macro_draft(
    duration_days: int = 3,
    scope: EventScope = EventScope.VACATION,
    total_budget: Decimal = Decimal("16000000"),
    is_prebooked: bool = False,
) -> MacroDraftOutput:
    transit_mode = "NONE" if scope == EventScope.DAY_HANGOUT else "FLIGHT"
    breakdown = build_budget_breakdown(
        total_budget=total_budget,
        scope=scope,
        transit_mode=transit_mode,
        is_transit_prebooked=is_prebooked,
    )
    themes = [
        DailyThemeDTO(day=idx, theme=f"Ngày {idx}: Khám phá điểm nổi bật")
        for idx in range(1, duration_days + 1)
    ]
    return MacroDraftOutput(
        duration_days=duration_days,
        scope=scope,
        budget_tier=BudgetTier.MODERATE,
        summary="Khung chương trình cân đối ngân sách và nhịp độ thoải mái.",
        transit_info=TransitInfoDTO(
            is_prebooked=is_prebooked or scope == EventScope.DAY_HANGOUT,
            transit_mode=transit_mode,
            total_transit_cost=breakdown.intercity_transit_budget,
        ),
        budget_breakdown=breakdown,
        daily_themes=themes,
    )


def test_classify_budget_tier_boundaries():
    assert classify_budget_tier(Decimal("500000")) == BudgetTier.BUDGET
    assert classify_budget_tier(Decimal("699999")) == BudgetTier.BUDGET
    assert classify_budget_tier(Decimal("700000")) == BudgetTier.MODERATE
    assert classify_budget_tier(Decimal("2000000")) == BudgetTier.MODERATE
    assert classify_budget_tier(Decimal("2000001")) == BudgetTier.LUXURY


def test_build_budget_breakdown_matrices():
    # 1. Vacation unbooked FLIGHT -> 30% intercity, 70% land split across 5 buckets
    vac_flight = build_budget_breakdown(
        total_budget=Decimal("10000000"),
        scope=EventScope.VACATION,
        transit_mode="FLIGHT",
        is_transit_prebooked=False,
    )
    assert vac_flight.intercity_transit_budget == Decimal("3000000")
    assert vac_flight.land_budget == Decimal("7000000")
    assert (
        vac_flight.accommodation_budget
        + vac_flight.dining_budget
        + vac_flight.attraction_budget
        + vac_flight.local_transport_budget
        + vac_flight.contingency_buffer
    ) == vac_flight.land_budget

    # 2. Vacation prebooked -> 0 intercity, 100% land
    vac_prebooked = build_budget_breakdown(
        total_budget=Decimal("10000000"),
        scope=EventScope.VACATION,
        transit_mode="FLIGHT",
        is_transit_prebooked=True,
    )
    assert vac_prebooked.intercity_transit_budget == Decimal("0")
    assert vac_prebooked.land_budget == Decimal("10000000")

    # 3. Vacation TRAIN unbooked -> 14% intercity (within 10-18%)
    vac_train = build_budget_breakdown(
        total_budget=Decimal("10000000"),
        scope=EventScope.VACATION,
        transit_mode="TRAIN",
        is_transit_prebooked=False,
    )
    assert vac_train.intercity_transit_budget == Decimal("1400000")
    assert vac_train.land_budget == Decimal("8600000")

    # 4. Day Hangout -> 0 intercity, 0 accommodation
    day_out = build_budget_breakdown(
        total_budget=Decimal("1200000"),
        scope=EventScope.DAY_HANGOUT,
    )
    assert day_out.intercity_transit_budget == Decimal("0")
    assert day_out.accommodation_budget == Decimal("0")
    assert day_out.dining_budget == Decimal("624000")
    assert day_out.attraction_budget == Decimal("396000")
    assert day_out.local_transport_budget == Decimal("120000")
    assert day_out.contingency_buffer == Decimal("60000")

    # 5. Zero budget edge case
    zero_bd = build_budget_breakdown(total_budget=Decimal("0"), scope=EventScope.VACATION)
    assert zero_bd.total_budget == Decimal("0")
    assert zero_bd.land_budget == Decimal("0")


def test_macro_draft_output_schema_enforcement():
    valid = _valid_macro_draft(duration_days=2)
    roadmap_dicts = valid.to_macro_roadmap_dicts()
    assert len(roadmap_dicts) == 2
    assert [RoadmapTheme.model_validate(item).day for item in roadmap_dicts] == [1, 2]

    # Mismatched day count
    with pytest.raises(ValidationError, match="daily_themes count"):
        MacroDraftOutput(
            **{
                **valid.model_dump(),
                "duration_days": 3,
            }
        )

    # Non-consecutive days [1, 3]
    with pytest.raises(ValidationError, match="consecutive"):
        MacroDraftOutput(
            **{
                **valid.model_dump(),
                "daily_themes": [
                    DailyThemeDTO(day=1, theme="A"),
                    DailyThemeDTO(day=3, theme="B"),
                ],
            }
        )

    # DAY_HANGOUT cannot have accommodation > 0 or duration > 1
    with pytest.raises(ValidationError, match="DAY_HANGOUT"):
        MacroDraftOutput(
            duration_days=1,
            scope=EventScope.DAY_HANGOUT,
            budget_tier=BudgetTier.BUDGET,
            summary="Day out",
            transit_info=TransitInfoDTO(is_prebooked=True, transit_mode="NONE"),
            budget_breakdown=BudgetBreakdownDTO(
                total_budget=Decimal("1000000"),
                is_transit_prebooked=True,
                intercity_transit_budget=Decimal("0"),
                land_budget=Decimal("1000000"),
                accommodation_budget=Decimal("300000"),
                dining_budget=Decimal("700000"),
            ),
            daily_themes=[DailyThemeDTO(day=1, theme="Cafe")],
        )

    # Unbooked FLIGHT outside 25-35% band rejected
    with pytest.raises(ValidationError, match="25% and 35%"):
        MacroDraftOutput(
            duration_days=2,
            scope=EventScope.VACATION,
            budget_tier=BudgetTier.MODERATE,
            summary="Bad flight ratio",
            transit_info=TransitInfoDTO(is_prebooked=False, transit_mode="FLIGHT"),
            budget_breakdown=BudgetBreakdownDTO(
                total_budget=Decimal("10000000"),
                is_transit_prebooked=False,
                intercity_transit_budget=Decimal("1000000"),  # 10%
                land_budget=Decimal("9000000"),
            ),
            daily_themes=[
                DailyThemeDTO(day=1, theme="Day 1"),
                DailyThemeDTO(day=2, theme="Day 2"),
            ],
        )
