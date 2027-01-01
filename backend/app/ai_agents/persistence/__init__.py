"""Persistence bridge mapping validated AI agent outputs into core SQLAlchemy tables."""

from __future__ import annotations

from app.ai_agents.persistence.enrichment import (  # noqa: F401
    _INACTIVE_STOP_STATUSES,
    _OTA_HOTEL_ID_PREFIXES,
    OVERVIEW_LOGISTICS_ROLES,
    _check_stop_time_non_overlap,
    _is_valid_grounded_ref_id,
    _normalize_theme_title,
    _pool_entry_matches_category,
    _reindex_day_stops_chronologically,
    _serialize_days_overview_to_roadmap,
    backfill_stop_backup_options_on_lock,
    ensure_real_backup_options,
    ensure_real_candidate_options,
    get_overview_role,
    is_fixed_anchor_stop,
    is_fixed_checkout_stop,
    is_luggage_drop_stop,
    is_ota_hotel_ref_id,
    is_overview_logistics_stop,
    is_transport_ref_id,
)
from app.ai_agents.persistence.macro_ops import MacroPersistenceMixin
from app.ai_agents.persistence.stop_ops import StopPersistenceMixin
from app.ai_agents.shared_helpers import (  # noqa: F401
    chronological_stop_key as _chronological_stop_key,
    to_vn_datetime as _to_vn_aware,
)
from app.services.plan_service import PlanService  # noqa: F401


class AgentPlanPersistenceService(MacroPersistenceMixin, StopPersistenceMixin):
    """Writes validated AI Agent drafts, curated stops, adaptations, and replies to `core.*`."""
