from datetime import date, datetime, timedelta
from enum import Enum
import re
from typing import Any, Dict, List, Optional, Tuple
import unicodedata

from pydantic import BaseModel, Field

from app.models.enums import BudgetTier, ChatMessageType

class FilterDecision(str, Enum):
    PASS_CHAT_ONLY = "PASS_CHAT_ONLY"
    ALLOW_PLAN_TRIGGER = "ALLOW_PLAN_TRIGGER"
    ALLOW_AGENT_QA = "ALLOW_AGENT_QA"
    NEEDS_CLARIFICATION = "NEEDS_CLARIFICATION"

class EventFilterContext(BaseModel):
    destination: Optional[str] = None
    location: Optional[str] = None
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    budget_tier: Optional[BudgetTier] = None
    macro_locked: bool = False
    final_locked: bool = False
    open_stops_count: Optional[int] = None

class ExtractedPlanningContext(BaseModel):
    destination: Optional[str] = None
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    duration_days: Optional[int] = Field(default=None, ge=1, le=30)
    date_expression: Optional[str] = None
    budget_tier: Optional[BudgetTier] = None
    dietary_preferences: Optional[Dict[str, Any]] = None

class InputFilterResult(BaseModel):
    decision: FilterDecision
    should_enqueue_ai: bool = False
    effective_message_type: ChatMessageType = ChatMessageType.CHAT
    task_type: Optional[str] = None
    missing_fields: List[str] = Field(default_factory=list)
    guidance_message: Optional[str] = None
    extracted_context: ExtractedPlanningContext = Field(
        default_factory=ExtractedPlanningContext
    )
    filter_reason: str = ""

    def to_metadata_dict(
        self,
        *,
        stream_entry_id: Optional[str] = None,
        guidance_message_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "decision": self.decision.value,
            "ai_enqueued": self.should_enqueue_ai and stream_entry_id is not None,
            "task_type": self.task_type,
            "missing_fields": list(self.missing_fields),
            "guidance_message": self.guidance_message,
            "filter_reason": self.filter_reason,
            "extracted_context": self.extracted_context.model_dump(
                mode="json", exclude_none=True
            ),
        }
        if stream_entry_id is not None:
            payload["stream_entry_id"] = stream_entry_id
        if guidance_message_id is not None:
            payload["guidance_message_id"] = guidance_message_id
        return payload

_MENTION_RE = re.compile(r"@(?:tripmate|agent)\b", re.IGNORECASE)
_SPAM_REPEAT_RE = re.compile(r"^(.)\1{4,}$")
_LAUGH_OR_ACK_RE = re.compile(
    r"^(?:ha|hi|he|ho|ka|kk|ah|oh|uh|ok|oke|okay|yes|no|vang|da|u|um|uhm|uk|ukie|yep|nope|lol|lmao)+$"
)

_CHITCHAT_EXACT_PHRASES = frozenset(
{
"hello",
"hi",
"hey",
"alo",
"chao",
"xin chao",
"chao ca nhom",
"chao moi nguoi",
"good morning",
"good evening",
"thanks",
"thank you",
"cam on",
"ok nhe",
"oke nhe",
"ok ban",
"duoc do",
"di may gio the",
"moi nguoi an gi chua",
"an gi chua",
"den dau roi",
"doi ti",
"cho ti",
}
)

_PLAN_TRIGGER_RE = re.compile(
    r"\b(?:"
    r"(?:len|lap|tao|goi y|lam|xay dung|thiet ke)\s+"
    r"(?:giup\s+(?:minh|nhom|toi|chung minh|bon minh)\s+)?"
    r"(?:lich trinh|ke hoach|lich di|lich|chuyen di|lo trinh)"
    r"|plan\s+(?:a\s+)?trip"
    r"|generate\s+(?:a\s+)?(?:plan|itinerary)"
    r"|create\s+(?:an?\s+)?itinerary"
    r")\b"
)

_QA_HINT_RE = re.compile(
    r"\b(?:"
    r"mon gi|an gi|an chay|khong cay|di ung|dac san|thuc don|menu|"
    r"quan nao|co gi ngon|thoi tiet|troi mua|mua to|trong nha|"
    r"mo cua|dong cua|may gio|gia ve|bao nhieu|o dau|gan day|"
    r"goi y mon|recommend|weather|dishes?|vegetarian|indoor"
    r")\b"
)

_CURATE_NEXT_OR_RETRY_RE = re.compile(
    r"\b(?:"
    r"thu lai|tim lai|retry|"
    r"(?:tao|tim|goi y|len|them)\s+(?:giup\s+(?:minh|nhom)\s+)?(?:diem|tram|dia diem)\s+(?:tiep theo|ke tiep|moi)|"
    r"diem tiep theo|tram tiep theo|tiep tuc tim|next stop|curate next|"
    r"tim tiep|len tiep|chang tiep theo|buoc tiep theo|trien di|trien nhe|len di|"
    r"goi y tiep|di tiep di|sang ngay(?:\s+\d+)?|tiep di|tiep nhe"
    r")\b"
)

_STAGE3_QA_OR_EDIT_RE = re.compile(
    r"\b(?:"
    r"thoi tiet|troi mua|mua khong|nhiet do|weather|"
    r"bao nhieu|chi phi|tong tien|ngan sach|ty gia|budget|cost|exchange|"
    r"cach bao xa|mat bao lau|may phut|bao xa|quang duong|distance|how long|"
    r"doi gio|chuyen gio|lui gio|day gio|doi moc|chinh gio|reschedule|"
    r"mo lai|reopen|doi diem|thay diem|xoa diem|bo diem|"
    r"them lua chon|them phuong an|them quan vao|chen them|"
    r"gio mo cua|dong cua|may gio|hom nay ngay may|review|danh gia|o dau"
    r")\b"
)

_UNKNOWN_DESTINATION_RE = re.compile(
    r"\b(?:chua biet di dau|chua chot diem den|di dau cung duoc|chua ro diem den)\b"
)

_KNOWN_DESTINATIONS: List[Tuple[str, str]] = sorted(
    [
        ("vinh ha long", "Vịnh Hạ Long"),
        ("trang an ninh binh", "Tràng An Ninh Bình"),
        ("tp ho chi minh", "TP. Hồ Chí Minh"),
        ("ho chi minh", "TP. Hồ Chí Minh"),
        ("buon ma thuot", "Buôn Ma Thuột"),
        ("kuala lumpur", "Kuala Lumpur"),
        ("da nang", "Đà Nẵng"),
        ("hoi an", "Hội An"),
        ("da lat", "Đà Lạt"),
        ("phu quoc", "Phú Quốc"),
        ("nha trang", "Nha Trang"),
        ("ha noi", "Hà Nội"),
        ("sai gon", "TP. Hồ Chí Minh"),
        ("tp hcm", "TP. Hồ Chí Minh"),
        ("tphcm", "TP. Hồ Chí Minh"),
        ("ha long", "Hạ Long"),
        ("ninh binh", "Ninh Bình"),
        ("quy nhon", "Quy Nhơn"),
        ("vung tau", "Vũng Tàu"),
        ("can tho", "Cần Thơ"),
        ("phan thiet", "Phan Thiết"),
        ("mui ne", "Mũi Né"),
        ("con dao", "Côn Đảo"),
        ("cat ba", "Cát Bà"),
        ("ha giang", "Hà Giang"),
        ("moc chau", "Mộc Châu"),
        ("phu yen", "Phú Yên"),
        ("tam dao", "Tam Đảo"),
        ("quang binh", "Quảng Bình"),
        ("phong nha", "Phong Nha"),
        ("hai phong", "Hải Phòng"),
        ("mang den", "Măng Đen"),
        ("sa pa", "Sa Pa"),
        ("sapa", "Sa Pa"),
        ("hue", "Huế"),
        ("chiang mai", "Chiang Mai"),
        ("singapore", "Singapore"),
        ("bangkok", "Bangkok"),
        ("phuket", "Phuket"),
        ("thai lan", "Thái Lan"),
        ("thailand", "Thái Lan"),
        ("malaysia", "Malaysia"),
        ("bali", "Bali"),
        ("tokyo", "Tokyo"),
        ("kyoto", "Kyoto"),
        ("osaka", "Osaka"),
        ("nhat ban", "Nhật Bản"),
        ("japan", "Nhật Bản"),
        ("seoul", "Seoul"),
        ("jeju", "Jeju"),
        ("han quoc", "Hàn Quốc"),
        ("korea", "Hàn Quốc"),
        ("dai loan", "Đài Loan"),
        ("taipei", "Taipei"),
        ("taiwan", "Đài Loan"),
        ("paris", "Paris"),
        ("london", "London"),
    ],
    key=lambda pair: len(pair[0]),
    reverse=True,
)

_GENERIC_LOCATION_RE = re.compile(
    r"(?:đi\s+du\s+lịch|du\s+lịch|lịch\s+trình\s+đi|kế\s+hoạch\s+đi|lên\s+lịch\s+đi|trip\s+to|visit)\s+"
    r"([A-ZÀ-Ỹa-zà-ỹ][A-ZÀ-Ỹa-zà-ỹ\s]{1,35})",
    re.IGNORECASE,
)

_LOCATION_TAIL_SPLIT_RE = re.compile(
    r"\b(?:từ|tu|ngày|ngay|trong|vào|vao|cuối|cuoi|tuần|tuan|cho|với|voi|"
    r"nhé|nhe|nha|giúp|giup|về|ve|khoảng|khoang|tầm|tam|for|from|on|in|\d)\b",
    re.IGNORECASE,
)

_INVALID_LOCATION_WORDS = frozenset(
    {
        "choi",
        "di choi",
        "dau",
        "du lich",
        "nghi duong",
        "an",
        "uong",
        "bien",
        "nui",
        "trip",
        "vacation",
        "giup",
        "giup minh",
        "cung nhau",
        "nhom",
        "ca nhom",
        "chua biet",
        "tbd",
        "unknown",
        "none",
    }
)

_ISO_DATE_RE = re.compile(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b")
_DMY_DATE_RE = re.compile(r"\b(\d{1,2})[/-](\d{1,2})[/-](\d{4})\b")
_DM_RANGE_RE = re.compile(
    r"(?:từ\s+(?:ngày\s+)?)?(\d{1,2})[/-](\d{1,2})\s*(?:-|–|—|đến|den|tới|toi|to)\s*(?:ngày\s+)?(\d{1,2})[/-](\d{1,2})\b",
    re.IGNORECASE,
)
_DM_SINGLE_RE = re.compile(
    r"(?:ngày|ngay|vào|vao|từ|tu)\s+(\d{1,2})[/-](\d{1,2})\b",
    re.IGNORECASE,
)
_ND_DURATION_RE = re.compile(r"\b(\d{1,2})\s*n\s*(\d{1,2})\s*d\b")
_VN_DAYS_RE = re.compile(r"\b(\d{1,2})\s*ngay(?:\s*(\d{1,2})\s*dem)?\b")
_EN_DAYS_RE = re.compile(r"\b(\d{1,2})\s*days?(?:\s*(\d{1,2})\s*nights?)?\b")
_WEEKEND_RE = re.compile(r"\b(?:cuoi tuan|weekend)\b")
_SINGLE_DAY_RE = re.compile(r"\b(?:trong ngay|day trip|hom nay|ngay mai|today|tomorrow)\b")

def _fold_text(text: str) -> str:
    normalized = unicodedata.normalize("NFD", text or "")
    stripped = "".join(ch for ch in normalized if unicodedata.category(ch) != "Mn")
    stripped = stripped.replace("đ", "d").replace("Đ", "D").lower()
    return re.sub(r"\s+", " ", stripped).strip()

def _strip_punctuation(text: str) -> str:
    return re.sub(r"[^\w\s]", " ", text).strip()

def _safe_date(year: int, month: int, day: int) -> Optional[date]:
    try:
        return date(year, month, day)
    except ValueError:
        return None

def _parse_date_value(raw: Any) -> Optional[date]:
    if raw is None:
        return None
    if isinstance(raw, datetime):
        return raw.date()
    if isinstance(raw, date):
        return raw
    if not isinstance(raw, str):
        return None
    text = raw.strip()
    if not text:
        return None

    iso_match = _ISO_DATE_RE.search(text)
    if iso_match:
        return _safe_date(
            int(iso_match.group(1)), int(iso_match.group(2)), int(iso_match.group(3))
        )

    dmy_match = _DMY_DATE_RE.search(text)
    if dmy_match:
        return _safe_date(
            int(dmy_match.group(3)), int(dmy_match.group(2)), int(dmy_match.group(1))
        )
    return None

def _parse_duration_value(raw: Any) -> Optional[int]:
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, int):
        return raw if 1 <= raw <= 30 else None
    if isinstance(raw, str):
        stripped = raw.strip()
        if stripped.isdigit():
            val = int(stripped)
            return val if 1 <= val <= 30 else None
        folded = _fold_text(stripped)
        for pattern in (_ND_DURATION_RE, _VN_DAYS_RE, _EN_DAYS_RE):
            match = pattern.search(folded)
            if match:
                val = int(match.group(1))
                return val if 1 <= val <= 30 else None
        if _WEEKEND_RE.search(folded):
            return 2
        if _SINGLE_DAY_RE.search(folded):
            return 1
    return None

def _clean_destination_candidate(raw: Any) -> Optional[str]:
    if not isinstance(raw, str):
        return None
    cleaned = re.sub(r"\s+", " ", raw).strip(" ,.;:!?-_\"'")
    if not cleaned:
        return None
    folded = _fold_text(cleaned)
    if not folded or folded in _INVALID_LOCATION_WORDS:
        return None
    return cleaned

def _extract_location(
    content: str,
    metadata: Optional[Dict[str, Any]],
    event_context: Optional[EventFilterContext],
    use_event_fallback: bool,
) -> Optional[str]:
    if metadata:
        for key in ("destination", "location", "dest", "city", "place"):
            candidate = _clean_destination_candidate(metadata.get(key))
            if candidate:
                return candidate

    folded = _fold_text(content)
    if not _UNKNOWN_DESTINATION_RE.search(folded):
        for key, canonical_name in _KNOWN_DESTINATIONS:
            if re.search(rf"(?<!\w){re.escape(key)}(?!\w)", folded):
                return canonical_name

        generic_match = _GENERIC_LOCATION_RE.search(content or "")
        if generic_match:
            raw_place = generic_match.group(1)
            trimmed = _LOCATION_TAIL_SPLIT_RE.split(raw_place, maxsplit=1)[0]
            candidate = _clean_destination_candidate(trimmed)
            if candidate and len(candidate) >= 2:
                return candidate

    if use_event_fallback and event_context is not None:
        for raw_val in (event_context.destination, event_context.location):
            candidate = _clean_destination_candidate(raw_val)
            if candidate:
                return candidate

    return None

def _extract_date_info(
    content: str,
    metadata: Optional[Dict[str, Any]],
    event_context: Optional[EventFilterContext],
    use_event_fallback: bool,
    reference_date: date,
) -> Tuple[Optional[date], Optional[date], Optional[int], Optional[str], Optional[str]]:
    start_dt: Optional[date] = None
    end_dt: Optional[date] = None
    duration_days: Optional[int] = None
    date_expr: Optional[str] = None

    if metadata:
        start_dt = _parse_date_value(metadata.get("start_date"))
        end_dt = _parse_date_value(metadata.get("end_date"))
        for key in ("duration_days", "days", "date_range"):
            if duration_days is None:
                duration_days = _parse_duration_value(metadata.get(key))
        if isinstance(metadata.get("date_range"), str) and not start_dt:
            text_dates = _extract_dates_from_text(metadata["date_range"], reference_date)
            start_dt, end_dt, duration_days_meta, expr_meta, err_meta = text_dates
            if err_meta:
                return start_dt, end_dt, None, expr_meta, err_meta
            duration_days = duration_days or duration_days_meta
            date_expr = expr_meta

        if start_dt and end_dt:
            if end_dt < start_dt:
                return start_dt, end_dt, None, None, "invalid_date_range"
            duration_days = (end_dt - start_dt).days + 1
            date_expr = f"{start_dt.isoformat()} -> {end_dt.isoformat()}"
            return start_dt, end_dt, duration_days, date_expr, None
        if start_dt and duration_days:
            end_dt = start_dt + timedelta(days=duration_days - 1)
            date_expr = f"{start_dt.isoformat()} -> {end_dt.isoformat()}"
            return start_dt, end_dt, duration_days, date_expr, None
        if start_dt:
            return start_dt, None, 1, start_dt.isoformat(), None
        if duration_days:
            return None, None, duration_days, f"{duration_days} ngày", None

    t_start, t_end, t_days, t_expr, t_err = _extract_dates_from_text(
        content, reference_date
    )
    if t_err:
        return t_start, t_end, None, t_expr, t_err
    if t_start or t_days:
        return t_start, t_end, t_days, t_expr, None

    if use_event_fallback and event_context is not None and event_context.start_date:
        ev_start = event_context.start_date
        ev_end = event_context.end_date or ev_start
        if ev_end < ev_start:
            return ev_start, ev_end, None, None, "invalid_date_range"
        ev_days = max(1, (ev_end - ev_start).days + 1)
        return (
            ev_start,
            ev_end,
            ev_days,
            f"{ev_start.isoformat()} -> {ev_end.isoformat()}",
            None,
        )

    return None, None, None, None, None

def _extract_dates_from_text(
    content: str, reference_date: date
) -> Tuple[Optional[date], Optional[date], Optional[int], Optional[str], Optional[str]]:
    text = content or ""
    folded = _fold_text(text)

    full_dates: List[date] = []
    for match in _ISO_DATE_RE.finditer(text):
        parsed = _safe_date(
            int(match.group(1)), int(match.group(2)), int(match.group(3))
        )
        if parsed:
            full_dates.append(parsed)
    for match in _DMY_DATE_RE.finditer(text):
        parsed = _safe_date(
            int(match.group(3)), int(match.group(2)), int(match.group(1))
        )
        if parsed:
            full_dates.append(parsed)

    duration_days: Optional[int] = None
    for pattern in (_ND_DURATION_RE, _VN_DAYS_RE, _EN_DAYS_RE):
        dur_match = pattern.search(folded)
        if dur_match:
            days_val = int(dur_match.group(1))
            if 1 <= days_val <= 30:
                duration_days = days_val
                break

    if len(full_dates) >= 2:
        start_dt, end_dt = full_dates[0], full_dates[1]
        if end_dt < start_dt:
            return start_dt, end_dt, None, None, "invalid_date_range"
        days = (end_dt - start_dt).days + 1
        return start_dt, end_dt, days, f"{start_dt.isoformat()} -> {end_dt.isoformat()}", None

    if len(full_dates) == 1:
        start_dt = full_dates[0]
        if duration_days:
            end_dt = start_dt + timedelta(days=duration_days - 1)
            return (
                start_dt,
                end_dt,
                duration_days,
                f"{start_dt.isoformat()} -> {end_dt.isoformat()}",
                None,
            )
        return start_dt, start_dt, 1, start_dt.isoformat(), None

    dm_range = _DM_RANGE_RE.search(text)
    if dm_range:
        d1, m1, d2, m2 = (int(dm_range.group(i)) for i in range(1, 5))
        start_dt = _safe_date(reference_date.year, m1, d1)
        end_dt = _safe_date(reference_date.year, m2, d2)
        if start_dt and end_dt:
            if end_dt < start_dt:
                return start_dt, end_dt, None, None, "invalid_date_range"
            days = (end_dt - start_dt).days + 1
            return (
                start_dt,
                end_dt,
                days,
                f"{start_dt.isoformat()} -> {end_dt.isoformat()}",
                None,
            )

    dm_single = _DM_SINGLE_RE.search(text)
    if dm_single:
        d1, m1 = int(dm_single.group(1)), int(dm_single.group(2))
        if not (d1 == 24 and m1 == 7):
            start_dt = _safe_date(reference_date.year, m1, d1)
            if start_dt:
                if duration_days:
                    end_dt = start_dt + timedelta(days=duration_days - 1)
                    return (
                        start_dt,
                        end_dt,
                        duration_days,
                        f"{start_dt.isoformat()} -> {end_dt.isoformat()}",
                        None,
                    )
                return start_dt, start_dt, 1, start_dt.isoformat(), None

    if duration_days:
        return None, None, duration_days, f"{duration_days} ngày", None
    if _WEEKEND_RE.search(folded):
        return None, None, 2, "cuối tuần (2 ngày)", None
    if _SINGLE_DAY_RE.search(folded):
        return None, None, 1, "1 ngày", None

    return None, None, None, None, None

def _parse_budget_tier(
    metadata: Optional[Dict[str, Any]],
    event_context: Optional[EventFilterContext],
) -> Optional[BudgetTier]:
    if metadata and metadata.get("budget_tier"):
        raw = metadata["budget_tier"]
        if isinstance(raw, BudgetTier):
            return raw
        if isinstance(raw, str):
            try:
                return BudgetTier(raw.strip().upper())
            except ValueError:
                pass
    if event_context and event_context.budget_tier:
        return event_context.budget_tier
    return None

def _is_noise_or_chitchat(content: str) -> bool:
    without_mention = _MENTION_RE.sub("", content or "").strip()
    if not without_mention:
        return True
    folded = _fold_text(without_mention)
    alnum_only = _strip_punctuation(folded)
    if not alnum_only:
        return True
    compact = alnum_only.replace(" ", "")
    if _SPAM_REPEAT_RE.match(compact) or _LAUGH_OR_ACK_RE.match(compact):
        return True
    if alnum_only in _CHITCHAT_EXACT_PHRASES:
        return True
    return False

def _build_guidance_message(
    missing_fields: List[str],
    destination: Optional[str],
    date_error: Optional[str],
) -> str:
    if date_error == "invalid_date_range":
        return (
            "Ngày kết thúc phải lớn hơn hoặc bằng ngày bắt đầu. "
            "Bạn vui lòng cung cấp lại khung ngày đi hợp lệ để TripMate AI lên lịch giúp bạn nhé."
        )
    if "location" in missing_fields and "date" in missing_fields:
        return (
            "Bạn muốn đi du lịch ở đâu và trong khoảng thời gian nào (ngày đi/về hoặc mấy ngày) "
            "để TripMate AI lên lịch giúp bạn nhé?"
        )
    if "location" in missing_fields:
        return (
            "Bạn muốn đi du lịch ở địa điểm nào để TripMate AI lên lịch giúp bạn nhé?"
        )
    place_hint = f" cho chuyến đi {destination}" if destination else ""
    return (
        f"Bạn dự định đi trong khoảng thời gian nào (ngày đi/về hoặc mấy ngày){place_hint} "
        "để TripMate AI lên lịch giúp bạn nhé?"
    )

class InputFilterService:
    @classmethod
    def evaluate(
        cls,
        *,
        content: str,
        message_type: ChatMessageType = ChatMessageType.CHAT,
        metadata: Optional[Dict[str, Any]] = None,
        event_context: Optional[EventFilterContext] = None,
        use_event_fallback: bool = True,
        reference_date: Optional[date] = None,
        awaiting_user_input: bool = False,
        native_clarification: bool = False,
        replied_to_ai: bool = False,
    ) -> InputFilterResult:
        ref_date = reference_date or date.today()
        raw_content = (content or "").strip()
        folded = _fold_text(raw_content)

        if message_type == ChatMessageType.SYSTEM:
            return InputFilterResult(
                decision=FilterDecision.PASS_CHAT_ONLY,
                should_enqueue_ai=False,
                effective_message_type=ChatMessageType.SYSTEM,
                filter_reason="system_message",
            )

        has_mention = bool(_MENTION_RE.search(raw_content))
        has_plan_trigger_phrase = bool(_PLAN_TRIGGER_RE.search(folded))
        has_qa_hint = bool(_QA_HINT_RE.search(folded))
        is_explicit_plan_type = message_type in (
            ChatMessageType.AGENT_TRIGGER,
            ChatMessageType.PREP_FORM,
        )
        is_explicit_qa_type = message_type == ChatMessageType.AGENT_QA
        is_addressed = has_mention or replied_to_ai

        # Issue 22: In group chat, NEVER auto-trigger AI on casual member-to-member chat
        # (even when awaiting_user_input=True). Only explicit @TripMate/@agent mentions,
        # direct replies to an AI message (reply_to), or explicit UI action message types trigger AI.
        without_mention = _MENTION_RE.sub("", raw_content).strip()
        is_bare_mention = has_mention and not _strip_punctuation(_fold_text(without_mention))
        is_progressive_phase2 = bool(
            event_context is not None
            and event_context.macro_locked
            and not event_context.final_locked
        )
        has_zero_open_stops = bool(
            is_progressive_phase2
            and event_context is not None
            and event_context.open_stops_count == 0
        )

        if not is_explicit_plan_type and not is_explicit_qa_type:
            if not is_addressed:
                return InputFilterResult(
                    decision=FilterDecision.PASS_CHAT_ONLY,
                    should_enqueue_ai=False,
                    effective_message_type=ChatMessageType.CHAT,
                    filter_reason="regular_group_chat",
                )
            # Issue 73: In Stage 3 (macro_locked && !final_locked) with 0 open voting stops,
            # a bare @TripMate mention summons CURATE_NEXT_STOP to read the group's recent discussion
            # and propose the next stop immediately.
            if is_bare_mention and has_zero_open_stops:
                return InputFilterResult(
                    decision=FilterDecision.ALLOW_PLAN_TRIGGER,
                    should_enqueue_ai=True,
                    effective_message_type=ChatMessageType.AGENT_TRIGGER,
                    task_type="CURATE_NEXT_STOP",
                    missing_fields=[],
                    guidance_message=None,
                    extracted_context=ExtractedPlanningContext(
                        destination=event_context.destination if event_context else None,
                        budget_tier=_parse_budget_tier(metadata, event_context),
                    ),
                    filter_reason="stage3_bare_mention_curate_next",
                )
            # Issue 66: Standalone @TripMate / @agent mention routes directly to Worker AGENT_QA
            # (with full recent_chat + update_trip_facts) instead of falling back to read-only SSE.
            if is_bare_mention:
                return cls._build_qa_result(
                    content=raw_content,
                    metadata=metadata,
                    event_context=event_context,
                    use_event_fallback=use_event_fallback,
                    reference_date=ref_date,
                    filter_reason="bare_agent_mention",
                )
            if _is_noise_or_chitchat(raw_content):
                return InputFilterResult(
                    decision=FilterDecision.PASS_CHAT_ONLY,
                    should_enqueue_ai=False,
                    effective_message_type=ChatMessageType.CHAT,
                    filter_reason="noise_or_chitchat",
                )

        if is_explicit_qa_type:
            if not is_bare_mention and _is_noise_or_chitchat(raw_content):
                return InputFilterResult(
                    decision=FilterDecision.PASS_CHAT_ONLY,
                    should_enqueue_ai=False,
                    effective_message_type=ChatMessageType.CHAT,
                    filter_reason="empty_qa_message",
                )
            return cls._build_qa_result(
                content=raw_content,
                metadata=metadata,
                event_context=event_context,
                use_event_fallback=use_event_fallback,
                reference_date=ref_date,
                filter_reason="bare_agent_mention" if is_bare_mention else "agent_qa_routed",
            )

        # Issues 55, 56, 73: While macro_locked == True and final_locked == False,
        # route explicit retry / next-stop continuation requests (or non-Q&A/non-edit prompts
        # when 0 open stops remain) directly to CURATE_NEXT_STOP so existing confirmed stops
        # are preserved and the group's recent discussion guides the next stop.
        if is_progressive_phase2 and (is_addressed or is_explicit_plan_type):
            if bool(_CURATE_NEXT_OR_RETRY_RE.search(folded)):
                return InputFilterResult(
                    decision=FilterDecision.ALLOW_PLAN_TRIGGER,
                    should_enqueue_ai=True,
                    effective_message_type=ChatMessageType.AGENT_TRIGGER,
                    task_type="CURATE_NEXT_STOP",
                    missing_fields=[],
                    guidance_message=None,
                    extracted_context=ExtractedPlanningContext(
                        destination=event_context.destination if event_context else None,
                        budget_tier=_parse_budget_tier(metadata, event_context),
                    ),
                    filter_reason="curate_next_stop_or_retry",
                )
            if (
                has_zero_open_stops
                and "?" not in raw_content
                and not has_qa_hint
                and not bool(_STAGE3_QA_OR_EDIT_RE.search(folded))
            ):
                return InputFilterResult(
                    decision=FilterDecision.ALLOW_PLAN_TRIGGER,
                    should_enqueue_ai=True,
                    effective_message_type=ChatMessageType.AGENT_TRIGGER,
                    task_type="CURATE_NEXT_STOP",
                    missing_fields=[],
                    guidance_message=None,
                    extracted_context=ExtractedPlanningContext(
                        destination=event_context.destination if event_context else None,
                        budget_tier=_parse_budget_tier(metadata, event_context),
                    ),
                    filter_reason="stage3_post_discussion_curate_next",
                )

        # When paused on `ask_user` AND explicitly addressed (@TripMate / reply to AI / UI action):
        # - Issue 12: If the user asks a pure Q&A question (`?` or Q&A hint without plan command),
        #   answer via AGENT_QA instead of hijacking into the `ask_user` checklist loop.
        # - Otherwise, resume CURATE_NEXT_STOP (in Phase 2) or GENERATE_PLAN (in Phase 1) natively.
        if awaiting_user_input and (is_addressed or is_explicit_plan_type):
            if (
                not is_explicit_plan_type
                and not has_plan_trigger_phrase
                and (has_qa_hint or "?" in raw_content)
            ):
                return cls._build_qa_result(
                    content=raw_content,
                    metadata=metadata,
                    event_context=event_context,
                    use_event_fallback=use_event_fallback,
                    reference_date=ref_date,
                )
            destination = _extract_location(
                content=raw_content,
                metadata=metadata,
                event_context=event_context,
                use_event_fallback=use_event_fallback,
            )
            start_dt, end_dt, duration_days, date_expr, date_error = _extract_date_info(
                content=raw_content,
                metadata=metadata,
                event_context=event_context,
                use_event_fallback=use_event_fallback,
                reference_date=ref_date,
            )
            extracted = ExtractedPlanningContext(
                destination=destination,
                start_date=None if date_error else start_dt,
                end_date=None if date_error else end_dt,
                duration_days=None if date_error else duration_days,
                date_expression=None if date_error else date_expr,
                budget_tier=_parse_budget_tier(metadata, event_context),
                dietary_preferences=(
                    metadata.get("dietary_preferences")
                    if isinstance(metadata, dict)
                    and isinstance(metadata.get("dietary_preferences"), dict)
                    else None
                ),
            )
            return InputFilterResult(
                decision=FilterDecision.ALLOW_PLAN_TRIGGER,
                should_enqueue_ai=True,
                effective_message_type=ChatMessageType.AGENT_TRIGGER,
                task_type="CURATE_NEXT_STOP" if is_progressive_phase2 else "GENERATE_PLAN",
                missing_fields=[],
                guidance_message=None,
                extracted_context=extracted,
                filter_reason="resume_awaiting_user_input",
            )

        # Issue 12: General @TripMate mentions or replies to AI without an explicit plan command
        # default to AGENT_QA (never accidentally triggering Phase 1 GENERATE_PLAN).
        if is_addressed and not is_explicit_plan_type and not has_plan_trigger_phrase:
            return cls._build_qa_result(
                content=raw_content,
                metadata=metadata,
                event_context=event_context,
                use_event_fallback=use_event_fallback,
                reference_date=ref_date,
            )

        destination = _extract_location(
            content=raw_content,
            metadata=metadata,
            event_context=event_context,
            use_event_fallback=use_event_fallback,
        )
        start_dt, end_dt, duration_days, date_expr, date_error = _extract_date_info(
            content=raw_content,
            metadata=metadata,
            event_context=event_context,
            use_event_fallback=use_event_fallback,
            reference_date=ref_date,
        )
        budget_tier = _parse_budget_tier(metadata, event_context)
        dietary_prefs = (
            metadata.get("dietary_preferences")
            if isinstance(metadata, dict)
            and isinstance(metadata.get("dietary_preferences"), dict)
            else None
        )

        extracted = ExtractedPlanningContext(
            destination=destination,
            start_date=None if date_error else start_dt,
            end_date=None if date_error else end_dt,
            duration_days=None if date_error else duration_days,
            date_expression=None if date_error else date_expr,
            budget_tier=budget_tier,
            dietary_preferences=dietary_prefs,
        )

        missing_fields: List[str] = []
        if not destination:
            missing_fields.append("location")
        if date_error or (start_dt is None and duration_days is None):
            missing_fields.append("date")

        effective_type = (
            message_type
            if is_explicit_plan_type
            else ChatMessageType.AGENT_TRIGGER
        )

        if (missing_fields or date_error) and not native_clarification:
            return InputFilterResult(
                decision=FilterDecision.NEEDS_CLARIFICATION,
                should_enqueue_ai=False,
                effective_message_type=effective_type,
                task_type=None,
                missing_fields=missing_fields,
                guidance_message=_build_guidance_message(
                    missing_fields=missing_fields,
                    destination=destination,
                    date_error=date_error,
                ),
                extracted_context=extracted,
                filter_reason=date_error or f"missing_{'_'.join(missing_fields)}",
            )

        return InputFilterResult(
            decision=FilterDecision.ALLOW_PLAN_TRIGGER,
            should_enqueue_ai=True,
            effective_message_type=effective_type,
            task_type="GENERATE_PLAN",
            missing_fields=missing_fields if native_clarification else [],
            guidance_message=None,
            extracted_context=extracted,
            filter_reason="native_agent_clarification"
            if (native_clarification and (missing_fields or date_error))
            else "core_parameters_validated",
        )

    @classmethod
    def _build_qa_result(
        cls,
        *,
        content: str,
        metadata: Optional[Dict[str, Any]],
        event_context: Optional[EventFilterContext],
        use_event_fallback: bool,
        reference_date: date,
        filter_reason: str = "agent_qa_routed",
    ) -> InputFilterResult:
        destination = _extract_location(
            content=content,
            metadata=metadata,
            event_context=event_context,
            use_event_fallback=use_event_fallback,
        )
        start_dt, end_dt, duration_days, date_expr, date_error = _extract_date_info(
            content=content,
            metadata=metadata,
            event_context=event_context,
            use_event_fallback=use_event_fallback,
            reference_date=reference_date,
        )
        extracted = ExtractedPlanningContext(
            destination=destination,
            start_date=None if date_error else start_dt,
            end_date=None if date_error else end_dt,
            duration_days=None if date_error else duration_days,
            date_expression=None if date_error else date_expr,
            budget_tier=_parse_budget_tier(metadata, event_context),
            dietary_preferences=(
                metadata.get("dietary_preferences")
                if isinstance(metadata, dict)
                and isinstance(metadata.get("dietary_preferences"), dict)
                else None
            ),
        )
        return InputFilterResult(
            decision=FilterDecision.ALLOW_AGENT_QA,
            should_enqueue_ai=True,
            effective_message_type=ChatMessageType.AGENT_QA,
            task_type="AGENT_QA",
            missing_fields=[],
            guidance_message=None,
            extracted_context=extracted,
            filter_reason=filter_reason,
        )