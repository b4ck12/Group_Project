"""Built-in airport directory and city/name to IATA code resolver."""

from dataclasses import dataclass
import re
import unicodedata

from plane_ticket.exceptions import ValidationError

_IATA_RE = re.compile(r"^[A-Za-z]{3}$")
_CURRENCY_RE = re.compile(r"^[A-Za-z]{3}$")

COUNTRY_CURRENCIES: dict[str, str] = {
    "Vietnam": "VND",
    "Thailand": "THB",
    "Singapore": "SGD",
    "Malaysia": "MYR",
    "South Korea": "KRW",
    "Japan": "JPY",
    "Taiwan": "TWD",
    "Hong Kong": "HKD",
    "China": "CNY",
    "Australia": "AUD",
    "United Kingdom": "GBP",
    "France": "EUR",
    "Germany": "EUR",
    "Netherlands": "EUR",
    "Italy": "EUR",
    "Spain": "EUR",
    "UAE": "AED",
    "Qatar": "QAR",
    "USA": "USD",
    "Canada": "CAD",
}


@dataclass(frozen=True, slots=True)
class AirportInfo:
    """Airport metadata for lookup and resolution."""

    code: str
    name: str
    city: str
    country: str
    aliases: tuple[str, ...] = ()


AIRPORTS: tuple[AirportInfo, ...] = (
    # Vietnam
    AirportInfo("HAN", "Noi Bai International Airport", "Hanoi", "Vietnam", ("ha noi", "hanoi", "noi bai")),
    AirportInfo("SGN", "Tan Son Nhat International Airport", "Ho Chi Minh City", "Vietnam", ("ho chi minh", "ho chi minh city", "tp hcm", "tphcm", "sai gon", "saigon", "tan son nhat")),
    AirportInfo("DAD", "Da Nang International Airport", "Da Nang", "Vietnam", ("da nang", "danang")),
    AirportInfo("PQC", "Phu Quoc International Airport", "Phu Quoc", "Vietnam", ("phu quoc", "phuquoc")),
    AirportInfo("CXR", "Cam Ranh International Airport", "Nha Trang", "Vietnam", ("nha trang", "cam ranh")),
    AirportInfo("HPH", "Cat Bi International Airport", "Hai Phong", "Vietnam", ("hai phong", "cat bi")),
    AirportInfo("HUI", "Phu Bai International Airport", "Hue", "Vietnam", ("hue", "phu bai")),
    AirportInfo("VCA", "Can Tho International Airport", "Can Tho", "Vietnam", ("can tho",)),
    AirportInfo("DLI", "Lien Khuong Airport", "Da Lat", "Vietnam", ("da lat", "dalat", "lien khuong")),
    AirportInfo("VII", "Vinh International Airport", "Vinh", "Vietnam", ("vinh",)),
    AirportInfo("UIH", "Phu Cat Airport", "Quy Nhon", "Vietnam", ("quy nhon", "phu cat")),
    AirportInfo("VCL", "Chu Lai Airport", "Quang Nam", "Vietnam", ("chu lai", "tam ky", "quang nam")),
    AirportInfo("THD", "Tho Xuan Airport", "Thanh Hoa", "Vietnam", ("thanh hoa", "tho xuan")),
    AirportInfo("VDO", "Van Don International Airport", "Quang Ninh", "Vietnam", ("van don", "ha long", "quang ninh")),
    AirportInfo("PXU", "Pleiku Airport", "Pleiku", "Vietnam", ("pleiku", "gia lai")),
    AirportInfo("BMV", "Buon Ma Thuot Airport", "Buon Ma Thuot", "Vietnam", ("buon ma thuot", "dak lak")),
    AirportInfo("VDH", "Dong Hoi Airport", "Dong Hoi", "Vietnam", ("dong hoi", "quang binh")),
    AirportInfo("VCS", "Con Dao Airport", "Con Dao", "Vietnam", ("con dao",)),
    AirportInfo("TBB", "Tuy Hoa Airport", "Tuy Hoa", "Vietnam", ("tuy hoa", "phu yen")),
    AirportInfo("DIN", "Dien Bien Phu Airport", "Dien Bien", "Vietnam", ("dien bien", "dien bien phu")),
    AirportInfo("CAH", "Ca Mau Airport", "Ca Mau", "Vietnam", ("ca mau",)),
    AirportInfo("VKG", "Rach Gia Airport", "Rach Gia", "Vietnam", ("rach gia",)),
    # Asia-Pacific
    AirportInfo("BKK", "Suvarnabhumi Airport", "Bangkok", "Thailand", ("bangkok",)),
    AirportInfo("DMK", "Don Mueang International Airport", "Bangkok", "Thailand", ("don mueang",)),
    AirportInfo("SIN", "Singapore Changi Airport", "Singapore", "Singapore", ("singapore", "changi")),
    AirportInfo("KUL", "Kuala Lumpur International Airport", "Kuala Lumpur", "Malaysia", ("kuala lumpur",)),
    AirportInfo("ICN", "Incheon International Airport", "Seoul", "South Korea", ("seoul", "incheon")),
    AirportInfo("NRT", "Narita International Airport", "Tokyo", "Japan", ("tokyo", "narita")),
    AirportInfo("HND", "Haneda Airport", "Tokyo", "Japan", ("haneda",)),
    AirportInfo("KIX", "Kansai International Airport", "Osaka", "Japan", ("osaka", "kansai")),
    AirportInfo("TPE", "Taoyuan International Airport", "Taipei", "Taiwan", ("taipei", "taoyuan")),
    AirportInfo("HKG", "Hong Kong International Airport", "Hong Kong", "Hong Kong", ("hong kong",)),
    AirportInfo("PVG", "Shanghai Pudong International Airport", "Shanghai", "China", ("shanghai", "pudong")),
    AirportInfo("PEK", "Beijing Capital International Airport", "Beijing", "China", ("beijing", "bac kinh")),
    AirportInfo("CAN", "Guangzhou Baiyun International Airport", "Guangzhou", "China", ("guangzhou", "quang chau")),
    AirportInfo("SYD", "Sydney Kingsford Smith Airport", "Sydney", "Australia", ("sydney",)),
    AirportInfo("MEL", "Melbourne Airport", "Melbourne", "Australia", ("melbourne",)),
    # Europe & Middle East
    AirportInfo("LHR", "Heathrow Airport", "London", "United Kingdom", ("london", "heathrow", "luan don")),
    AirportInfo("CDG", "Charles de Gaulle Airport", "Paris", "France", ("paris",)),
    AirportInfo("FRA", "Frankfurt Airport", "Frankfurt", "Germany", ("frankfurt",)),
    AirportInfo("AMS", "Amsterdam Airport Schiphol", "Amsterdam", "Netherlands", ("amsterdam", "schiphol")),
    AirportInfo("DXB", "Dubai International Airport", "Dubai", "UAE", ("dubai",)),
    AirportInfo("DOH", "Hamad International Airport", "Doha", "Qatar", ("doha",)),
    # Americas
    AirportInfo("JFK", "John F. Kennedy International Airport", "New York", "USA", ("new york",)),
    AirportInfo("LAX", "Los Angeles International Airport", "Los Angeles", "USA", ("los angeles",)),
    AirportInfo("SFO", "San Francisco International Airport", "San Francisco", "USA", ("san francisco",)),
    AirportInfo("ORD", "O'Hare International Airport", "Chicago", "USA", ("chicago",)),
    AirportInfo("YYZ", "Toronto Pearson International Airport", "Toronto", "Canada", ("toronto",)),
    AirportInfo("YVR", "Vancouver International Airport", "Vancouver", "Canada", ("vancouver",)),
)


def _normalize(text: str) -> str:
    s = text.strip().replace("đ", "d").replace("Đ", "D")
    decomposed = unicodedata.normalize("NFD", s)
    stripped = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    cleaned = re.sub(r"[^a-zA-Z0-9\s]", " ", stripped).lower()
    return re.sub(r"\s+", " ", cleaned).strip()


def resolve_airport(query: str, field_name: str = "airport") -> str:
    """Resolve a 3-letter IATA code or city/airport name to an uppercase IATA code."""
    raw = query.strip()
    if _IATA_RE.fullmatch(raw):
        return raw.upper()

    norm = _normalize(raw)
    if not norm:
        raise ValidationError(f"{field_name} cannot be empty")

    for ap in AIRPORTS:
        candidates = (
            _normalize(ap.city),
            _normalize(ap.name),
            *(_normalize(a) for a in ap.aliases),
        )
        if norm in candidates:
            return ap.code

    for ap in AIRPORTS:
        candidates = (
            _normalize(ap.city),
            _normalize(ap.name),
            *(_normalize(a) for a in ap.aliases),
        )
        if any(norm in c for c in candidates if len(norm) >= 3):
            return ap.code

    raise ValidationError(
        f"{field_name} must be a 3-letter IATA code or known city name, got {query!r}"
    )


def search_airports(query: str) -> list[AirportInfo]:
    """Search built-in airports by code, city, airport name, or country."""
    norm = _normalize(query)
    if not norm:
        return []
    matches: list[AirportInfo] = []
    for ap in AIRPORTS:
        haystack = " ".join(
            [ap.code.lower(), _normalize(ap.city), _normalize(ap.name), _normalize(ap.country)]
            + [_normalize(a) for a in ap.aliases]
        )
        if norm in haystack:
            matches.append(ap)
    return matches


def get_airport_info(code_or_query: str) -> AirportInfo | None:
    """Return AirportInfo for a known IATA code or city name, or None if unknown."""
    try:
        code = resolve_airport(code_or_query)
    except ValidationError:
        return None
    for ap in AIRPORTS:
        if ap.code == code:
            return ap
    return None


def get_currency_for_airport(origin: str, default: str = "USD") -> str:
    """Return the local ISO 4217 currency code for an origin airport/city."""
    info = get_airport_info(origin)
    if info is None:
        return default.strip().upper()
    return COUNTRY_CURRENCIES.get(info.country, default.strip().upper())


def resolve_currency(
    currency: str | None,
    origin: str | None = None,
    default: str = "USD",
) -> str:
    """Resolve 'auto'/None to the origin country's currency, or validate a 3-letter ISO code."""
    if currency is None or currency.strip().lower() == "auto":
        if origin:
            return get_currency_for_airport(origin, default=default)
        return default.strip().upper()
    cleaned = currency.strip().upper()
    if not _CURRENCY_RE.fullmatch(cleaned):
        raise ValidationError(
            f"currency must be 'auto' or a 3-letter ISO 4217 code (e.g. VND, USD, JPY, GBP), got {currency!r}"
        )
    return cleaned
