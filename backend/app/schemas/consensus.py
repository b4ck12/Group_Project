from __future__ import annotations
from datetime import datetime
from typing import Dict, List, Optional
from pydantic import BaseModel, ConfigDict, Field, model_validator
from app.models.enums import StopCategory, StopStatus, VoteValue


# Initial pool size seeded per stop; multi-option swap allows cycling & fetching more (PR #30).
DEFAULT_INITIAL_BACKUP_OPTIONS = 2
MAX_BACKUP_OPTIONS = DEFAULT_INITIAL_BACKUP_OPTIONS


class RoadmapTheme(BaseModel):
    day: int
    theme: str

    model_config = ConfigDict(from_attributes=True)


class BackupOption(BaseModel):
    option_index: int = Field(default=2, ge=2)
    place_name: str
    place_ref_id: str
    category: StopCategory
    estimated_cost: float
    distance_km: float
    address: Optional[str] = None
    lat: Optional[float] = None
    lng: Optional[float] = None

    model_config = ConfigDict(from_attributes=True)


class MacroLockRequest(BaseModel):
    pass


class MacroLockResponse(BaseModel):
    event_id: str
    macro_locked: bool
    locked_at: datetime
    roadmap_themes: List[RoadmapTheme] = []

    model_config = ConfigDict(from_attributes=True)


class FinalLockRequest(BaseModel):
    pass


class FinalLockResponse(BaseModel):
    event_id: str
    final_locked: bool
    locked_at: datetime
    total_stops: int
    total_budget: str

    model_config = ConfigDict(from_attributes=True)


class CandidateOption(BaseModel):
    candidate_id: str = Field(..., min_length=1, max_length=100)
    place_name: str = Field(..., min_length=1, max_length=255)
    place_ref_id: str = Field(..., min_length=1, max_length=255)
    category: StopCategory
    address: Optional[str] = None
    lat: Optional[float] = None
    lng: Optional[float] = None
    estimated_cost: Optional[float] = Field(default=0.0, ge=0.0)
    distance_km: Optional[float] = Field(default=None, ge=0.0)
    image_url: Optional[str] = None
    description: Optional[str] = None
    matched_desire: Optional[Dict[str, str]] = None
    is_indoor_backup: bool = False
    start_time: Optional[datetime] = None
    end_time: Optional[datetime] = None
    duration_minutes: Optional[int] = Field(default=None, gt=0)
    votes: List[str] = Field(default_factory=list)

    model_config = ConfigDict(from_attributes=True)


class CandidateVoteSummary(BaseModel):
    candidate_id: str
    place_name: str
    votes_count: int = Field(default=0, ge=0)
    voters: List[str] = Field(default_factory=list)

    model_config = ConfigDict(from_attributes=True)


class StopVoteRequest(BaseModel):
    candidate_id: str = Field(..., min_length=1, max_length=100)
    comment: Optional[str] = None


class StopVoteResponse(BaseModel):
    stop_id: str
    selected_candidate_id: Optional[str] = None
    quorum_reached: bool = False
    stop_status: StopStatus = StopStatus.VOTING_OPEN
    next_unlocked_stop_id: Optional[str] = None
    candidates: List[CandidateVoteSummary] = Field(default_factory=list)

    model_config = ConfigDict(from_attributes=True)


class StopLockRequest(BaseModel):
    candidate_id: Optional[str] = Field(default=None, min_length=1, max_length=100)


class AutoLockPlanStopsResponse(BaseModel):
    plan_id: str
    locked_stops_count: int = 0
    locked_stop_ids: List[str] = Field(default_factory=list)

    model_config = ConfigDict(from_attributes=True)


class StopSwapRequest(BaseModel):
    target_backup_place_ref_id: Optional[str] = None
    cycle_next: bool = False
    change_reason: Optional[str] = None

    @model_validator(mode="after")
    def validate_target_or_cycle(self) -> "StopSwapRequest":
        if not self.cycle_next and not self.target_backup_place_ref_id:
            raise ValueError(
                "Provide either 'target_backup_place_ref_id' or set 'cycle_next=True'."
            )
        return self


class StopSwapResponse(BaseModel):
    previous_stop_id: str
    new_stop_id: str
    new_place_name: str
    selected_option_index: int = Field(default=2, ge=2)
    category: StopCategory
    lat: float
    lng: float
    stop_status: StopStatus = StopStatus.SELECTED_AFTER_VOTE
    replaced_by_stop_id: str
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class FetchMoreBackupsRequest(BaseModel):
    clarification_notes: Optional[str] = None
    dietary_filter: Optional[str] = None
    exclude_place_ref_ids: List[str] = Field(default_factory=list)


class FetchMoreBackupsResponse(BaseModel):
    stop_id: str
    backup_options: List[BackupOption] = Field(default_factory=list)
    needs_clarification: bool = False
    clarification_question: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


class StopAdaptationRequest(BaseModel):
    new_place_name: str
    new_place_ref_id: str
    change_reason: str = Field(..., min_length=1, max_length=500)
    address: Optional[str] = None
    lat: Optional[float] = None
    lng: Optional[float] = None
    estimated_cost: Optional[float] = None
    category: Optional[StopCategory] = None
    note: Optional[str] = None


class StopAdaptationResponse(BaseModel):
    previous_stop_id: str
    new_stop_id: str
    new_place_name: str
    new_place_ref_id: str
    stop_status: StopStatus = StopStatus.ADAPTED_ON_TRIP
    replaced_by_stop_id: str
    change_reason: str
    cloned_plan_id: Optional[str] = None
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class MacroOptionSuggestRequest(BaseModel):
    feedback: str = Field(..., min_length=1, max_length=1000)
    preferred_theme: Optional[str] = Field(default=None, max_length=255)
    vote: VoteValue = VoteValue.UP

    @model_validator(mode="after")
    def ensure_positive_vote_only(self) -> "MacroOptionSuggestRequest":
        if self.vote == VoteValue.DOWN:
            raise ValueError("Only positive vote (UP/NEUTRAL) is allowed; Dislike is disabled.")
        return self


class DayThemeSuggestRequest(BaseModel):
    day_number: int = Field(..., ge=1)
    suggested_theme: str = Field(..., min_length=1, max_length=255)
    note: Optional[str] = Field(default=None, max_length=500)


class StopCandidateSuggestRequest(BaseModel):
    place_name: str = Field(..., min_length=1, max_length=255)
    place_ref_id: Optional[str] = Field(default=None, max_length=255)
    category: StopCategory = StopCategory.OTHER
    address: Optional[str] = Field(default=None, max_length=500)
    reason: Optional[str] = Field(default=None, max_length=500)


class FeedbackSuggestResponse(BaseModel):
    event_id: str
    plan_id: str
    target_type: str
    status: str = "QUEUED_FOR_TRIPMATE"
    message: str
    added_candidate_id: Optional[str] = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class CurateNextStopRequest(BaseModel):
    target_day: Optional[int] = Field(default=None, ge=1, le=30)
    note: Optional[str] = Field(default=None, max_length=500)


class CurateNextStopResponse(BaseModel):
    event_id: str
    plan_id: str
    status: str = "QUEUED"
    message: str
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)
