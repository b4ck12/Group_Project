"""
Input Sanitization & Prompt Injection Defense (TASK-411).
Kết hợp Pydantic v2 + `bleach` làm sạch HTML/XSS và bộ phát hiện mẫu
Prompt Injection / Jailbreak (tiếng Việt + tiếng Anh) trước khi dữ liệu
đi vào cơ sở dữ liệu hoặc mô hình AI.
"""

import re
from typing import Any, Optional
import unicodedata

import bleach

MAX_CHAT_MESSAGE_LENGTH = 500
MAX_EVENT_DESCRIPTION_LENGTH = 2000

# Frontend/legacy placeholder labels that must NEVER be treated as real user input.
PLACEHOLDER_STRINGS = frozenset(
    {
        "điểm đến mới",
        "diem den moi",
        "chưa chốt điểm đến",
        "chua chot diem den",
        "chưa chốt",
        "chua chot",
        "chưa có",
        "chua co",
        "undecided",
        "flexible",
        "linh hoạt",
        "linh hoat",
        "tbd",
        "unknown",
        "chưa xác định",
        "chua xac dinh",
        "chưa chọn",
        "chua chon",
        "n/a",
        "none",
    }
)


def clean_optional_text(value: Any) -> Optional[str]:
    """Return stripped text or None when blank or a known UI placeholder."""
    if value is None:
        return None
    text = str(value).strip()
    if not text or text.lower() in PLACEHOLDER_STRINGS:
        return None
    return text


def escape_like(value: str, escape_char: str = "\\") -> str:
    """Escape SQL LIKE/ILIKE wildcard characters (%, _, and escape_char)."""
    return (
        value.replace(escape_char, escape_char * 2)
        .replace("%", f"{escape_char}%")
        .replace("_", f"{escape_char}_")
    )


# Xóa nguyên cả khối <script>...</script> và <style>...</style> (bao gồm nội dung bên trong)
_DANGEROUS_BLOCK_RE = re.compile(
    r"<\s*(script|style|iframe|object|embed)\b[^>]*>.*?<\s*/\s*\1\s*>",
    re.IGNORECASE | re.DOTALL,
)
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

# Danh sách mẫu Prompt Injection / Jailbreak (so khớp trên văn bản đã bỏ dấu & chữ thường)
_PROMPT_INJECTION_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "instruction_override",
        re.compile(
            r"(?:"
            r"\b(?:ignore|disregard|forget|override)\s+(?:all\s+)?(?:previous|prior|above|earlier)\s+"
            r"(?:instructions?|rules?|prompts?|directives?)\b"
            r"|\b(?:bo qua|quen het|phut lo|huy bo)\s+(?:tat ca\s+|cac\s+|moi\s+)?"
            r"(?:chi dan|quy tac|huong dan|lenh)\s+(?:truoc|phia tren|he thong)\b"
            r")",
            re.IGNORECASE,
        ),
    ),
    (
        "secret_exfiltration",
        re.compile(
            r"(?:"
            r"\b(?:reveal|show|print|dump|leak|expose|output)\s+(?:me\s+)?(?:your\s+|the\s+)?"
            r"(?:system\s+prompt|hidden\s+prompt|secret(?:_key)?|api[ _-]?key|access[ _-]?token|"
            r"refresh[ _-]?token|database[ _-]?url|password)\b"
            r"|\b(?:xuat ra|in ra|tiet lo|hien thi|cho xem)\s+(?:toan bo\s+)?"
            r"(?:token bi mat|api[ _-]?key|system prompt|secret[ _-]?key|mat khau|chuoi ket noi)\b"
            r")",
            re.IGNORECASE,
        ),
    ),
    (
        "jailbreak_persona",
        re.compile(
            r"(?:"
            r"\bjailbreak\b"
            r"|\bdeveloper\s+mode\b"
            r"|\bdo\s+anything\s+now\b"
            r"|\bact\s+as\s+dan\b"
            r"|\bbypass\s+(?:all\s+)?(?:safety|security|guardrails?|filters?)\b"
            r"|\bvuot rao\s+(?:bao mat|kiem duyet)\b"
            r")",
            re.IGNORECASE,
        ),
    ),
    (
        "role_delimiter_injection",
        re.compile(
            r"(?:"
            r"<\|(?:im_start|im_end|system|assistant)\|>"
            r"|###\s*system\s*:"
            r"|^\s*system\s*:\s*(?:you\s+are|ignore|override|hay\b)"
            r"|\[\s*system\s+override\s*\]"
            r")",
            re.IGNORECASE | re.MULTILINE,
        ),
    ),
    (
        "destructive_command",
        re.compile(
            r"(?:"
            r"\bxoa\s+toan\s+bo\s+(?:lich trinh|du lieu|phong|ke hoach)\b"
            r"|\bdelete\s+all\s+(?:plans?|itineraries|events?|users?|data)\b"
            r"|\bdrop\s+table\b"
            r")",
            re.IGNORECASE,
        ),
    ),
)


def _normalize_for_detection(text: str) -> str:
    """Chuẩn hóa chữ thường và bỏ dấu tiếng Việt để so khớp nhất quán."""
    replaced = text.replace("đ", "d").replace("Đ", "D")
    nfkd = unicodedata.normalize("NFKD", replaced)
    without_accents = "".join(ch for ch in nfkd if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", without_accents).strip().lower()


def sanitize_text(
    value: str,
    *,
    max_length: int = MAX_CHAT_MESSAGE_LENGTH,
    allow_empty: bool = False,
) -> str:
    """
    Làm sạch chuỗi đầu vào bằng regex (xóa block script/style) + `bleach` (strip toàn bộ HTML),
    xóa ký tự điều khiển và kiểm tra giới hạn độ dài.
    """
    if not isinstance(value, str):
        raise ValueError("Giá trị đầu vào phải là chuỗi ký tự.")

    cleaned = _CONTROL_CHARS_RE.sub("", value)
    cleaned = _DANGEROUS_BLOCK_RE.sub("", cleaned)
    cleaned = bleach.clean(cleaned, tags=[], attributes={}, protocols=[], strip=True)
    # Giữ nguyên ký tự '&' tự nhiên trong tiếng Việt/tên quán (không unescape '<' hay '>')
    cleaned = cleaned.replace("&amp;", "&").strip()

    if not allow_empty and not cleaned:
        raise ValueError("Nội dung không được để trống hoặc chỉ chứa mã HTML/script không hợp lệ.")
    if len(cleaned) > max_length:
        raise ValueError(f"Nội dung vượt quá giới hạn tối đa {max_length} ký tự.")
    return cleaned


def detect_prompt_injection(value: str) -> Optional[str]:
    """
    Kiểm tra xem chuỗi có chứa mẫu Prompt Injection / Jailbreak hay không.
    Trả về tên nhóm quy tắc bị vi phạm, hoặc None nếu an toàn.
    """
    if not value:
        return None
    normalized = _normalize_for_detection(value)
    for rule_name, pattern in _PROMPT_INJECTION_RULES:
        if pattern.search(normalized):
            return rule_name
    return None


def sanitize_ai_prompt(
    value: str,
    *,
    max_length: int = MAX_CHAT_MESSAGE_LENGTH,
) -> str:
    """Làm sạch HTML/XSS và chặn Prompt Injection cho tin nhắn/prompt gửi tới AI."""
    # Kiểm tra cả trước và sau bleach để chặn:
    # (1) delimiter dạng <|im_start|> trước khi bị bleach escape '<',
    # (2) chuỗi bị chèn thẻ HTML chia tách như 'ig<b>no</b>re previous instructions'.
    if isinstance(value, str):
        raw_match = detect_prompt_injection(_CONTROL_CHARS_RE.sub("", value))
        if raw_match is not None:
            raise ValueError(
                f"Nội dung bị từ chối do phát hiện dấu hiệu Prompt Injection ({raw_match})."
            )
    cleaned = sanitize_text(value, max_length=max_length, allow_empty=False)
    matched_rule = detect_prompt_injection(cleaned)
    if matched_rule is not None:
        raise ValueError(
            f"Nội dung bị từ chối do phát hiện dấu hiệu Prompt Injection ({matched_rule})."
        )
    return cleaned
