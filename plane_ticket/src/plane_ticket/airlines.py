"""Airline directory, official booking links, and alias matching helpers."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class AirlineInfo:
    """Metadata for a supported airline carrier."""

    code: str
    name: str
    aliases: tuple[str, ...]
    official_url: str


VIETNAM_AIRLINES: tuple[AirlineInfo, ...] = (
    AirlineInfo(
        code="VN",
        name="Vietnam Airlines",
        aliases=("vn", "vna", "vietnam airlines", "vietnamairline", "vietnamairlines"),
        official_url="https://www.vietnamairlines.com/vn/vi/home",
    ),
    AirlineInfo(
        code="VJ",
        name="Vietjet Air",
        aliases=("vj", "vietjet", "vietjet air", "vietjetair"),
        official_url="https://www.vietjetair.com/vi",
    ),
    AirlineInfo(
        code="QH",
        name="Bamboo Airways",
        aliases=("qh", "bamboo", "bamboo airways", "bambooairways"),
        official_url="https://www.bambooairways.com/vn/vi",
    ),
    AirlineInfo(
        code="VU",
        name="Vietravel Airlines",
        aliases=("vu", "vietravel", "vietravel airlines", "vietravelairlines"),
        official_url="https://www.vietravelairlines.com/vn/vi",
    ),
    AirlineInfo(
        code="9G",
        name="Sun PhuQuoc Airways",
        aliases=("9g", "sun phuquoc", "sun phuquoc airways", "spa"),
        official_url="https://www.sunphuquocairways.com/vn/vi",
    ),
)


def _find_airline(query: str) -> AirlineInfo | None:
    needle = query.strip().lower()
    if not needle:
        return None
    for info in VIETNAM_AIRLINES:
        if needle == info.code.lower() or needle == info.name.lower() or needle in info.aliases:
            return info
        if any(a in needle or needle in a for a in info.aliases if len(a) >= 4):
            return info
    return None


def get_airline_booking_url(airline_name_or_code: str) -> str | None:
    """Return the official booking website URL for a known Vietnamese airline."""
    info = _find_airline(airline_name_or_code)
    return info.official_url if info else None


def matches_airline_query(airlines: list[str], query: str | None) -> bool:
    """Return True if any carrier in `airlines` matches a name, alias, or IATA code."""
    if not query:
        return True
    needle = query.strip().lower()
    matched_info = _find_airline(needle)
    for name in airlines:
        name_low = name.strip().lower()
        if needle in name_low:
            return True
        if matched_info is not None:
            info_for_name = _find_airline(name_low)
            if info_for_name is not None and info_for_name.code == matched_info.code:
                return True
    return False
