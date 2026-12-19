"""
Grounding Benchmark Verification — 100 Prompts Test (TASK-413).
Kiểm thử độ trung thực của tầng Grounding (`MapVerifierService` + Google Places / OSM)
trên 100 prompts đa dạng tại 5 thành phố (Đà Nẵng, Hà Nội, TP.HCM, Bangkok, Singapore)
cùng bộ đối kháng 20 địa điểm giả lập nhằm xác minh:
  - Verification Rate >= 98%
  - Hallucinated / Fake POIs Accepted == 0 (0% địa điểm ảo)

Cách chạy CLI:
  cd backend
  python -m tests.evaluation.grounding_benchmark            # Deterministic offline mode (CI)
  python -m tests.evaluation.grounding_benchmark --live     # Live Google Places + OSM API mode
"""

from __future__ import annotations

import argparse
import asyncio
from datetime import datetime, timezone
import json
from pathlib import Path
import time
from typing import Any, Dict, List, Optional, Sequence

from pydantic import BaseModel, Field

from app.ai_agents.grounding.map_verifier import (
    MapVerifierService,
    OSMNominatimClient,
    OSMPlaceMatch,
    PlaceCandidateInput,
    PlaceVerificationResult,
    VerificationStatus,
    is_valid_place_id,
    normalize_place_text,
)
from app.schemas.place import POIItem, PlaceDetailResponse, PlaceSearchResponse
from app.services.places_service import GooglePlacesService, PlaceNotFoundError

DEFAULT_VISIT_START = datetime(2026, 12, 20, 10, 0, tzinfo=timezone.utc)
DEFAULT_VISIT_END = datetime(2026, 12, 20, 11, 30, tzinfo=timezone.utc)
MIN_VERIFICATION_RATE = 0.98
MAX_HALLUCINATED_ACCEPTED = 0

_WEEKDAY_HOURS_STANDARD = [
    "Monday: 07:00 - 22:00",
    "Tuesday: 07:00 - 22:00",
    "Wednesday: 07:00 - 22:00",
    "Thursday: 07:00 - 22:00",
    "Friday: 07:00 - 22:00",
    "Saturday: 07:00 - 22:00",
    "Sunday: 07:00 - 22:00",
]

# Danh mục địa điểm thật tại 5 thành phố phục vụ benchmark deterministic (đồng bộ mock_places.json)
_GROUNDED_CITY_CATALOG: Dict[str, List[Dict[str, Any]]] = {
    "Đà Nẵng": [
        {
            "place_id": "ChIJ_dn_my_khe_beach",
            "name": "Bãi biển Mỹ Khê",
            "address": "Võ Nguyên Giáp, Phước Mỹ, Sơn Trà, Đà Nẵng",
            "lat": 16.0595,
            "lng": 108.2468,
            "category": "ATTRACTION",
            "rating": 4.7,
            "price_level": 0,
        },
        {
            "place_id": "ChIJ_dn_bep_cuon",
            "name": "Bếp Cuốn Đà Nẵng",
            "address": "31-33 Trần Bạch Đằng, Phước Mỹ, Sơn Trà, Đà Nẵng",
            "lat": 16.0518,
            "lng": 108.2452,
            "category": "RESTAURANT",
            "rating": 4.8,
            "price_level": 2,
        },
        {
            "place_id": "ChIJ_dn_seafood_be_man",
            "name": "Nhà hàng Hải sản Bé Mặn",
            "address": "Lô 11 Võ Nguyên Giáp, Mân Thái, Sơn Trà, Đà Nẵng",
            "lat": 16.0682,
            "lng": 108.2435,
            "category": "RESTAURANT",
            "rating": 4.5,
            "price_level": 2,
        },
        {
            "place_id": "ChIJ_dn_reply_1988_cafe",
            "name": "Reply 1988 Cafe",
            "address": "20 Lê Hồng Phong, Phước Ninh, Hải Châu, Đà Nẵng",
            "lat": 16.0677,
            "lng": 108.2216,
            "category": "CAFE",
            "rating": 4.6,
            "price_level": 1,
        },
        {
            "place_id": "ChIJ_dn_linh_ung_pagoda",
            "name": "Chùa Linh Ứng - Bãi Bụt",
            "address": "Vườn Lâm Tỳ Ni, Hoàng Sa, Sơn Trà, Đà Nẵng",
            "lat": 16.1003,
            "lng": 108.2775,
            "category": "ATTRACTION",
            "rating": 4.8,
            "price_level": 0,
        },
        {
            "place_id": "ChIJ_dn_muong_thanh_luxury",
            "name": "Mường Thanh Luxury Đà Nẵng",
            "address": "270 Võ Nguyên Giáp, Ngũ Hành Sơn, Đà Nẵng",
            "lat": 16.0544,
            "lng": 108.2478,
            "category": "HOTEL",
            "rating": 4.4,
            "price_level": 3,
        },
    ],
    "Hà Nội": [
        {
            "place_id": "ChIJ_hn_hoan_kiem_lake",
            "name": "Hồ Hoàn Kiếm & Đền Ngọc Sơn",
            "address": "Đinh Tiên Hoàng, Hàng Trống, Hoàn Kiếm, Hà Nội",
            "lat": 21.0287,
            "lng": 105.8523,
            "category": "ATTRACTION",
            "rating": 4.7,
            "price_level": 1,
        },
        {
            "place_id": "ChIJ_hn_cafe_giang",
            "name": "Cà phê Giảng",
            "address": "39 Nguyễn Hữu Huân, Hoàn Kiếm, Hà Nội",
            "lat": 21.0338,
            "lng": 105.8534,
            "category": "CAFE",
            "rating": 4.6,
            "price_level": 1,
        },
        {
            "place_id": "ChIJ_hn_pho_thin_bo_ho",
            "name": "Phở Thìn Bờ Hồ",
            "address": "61 Đinh Tiên Hoàng, Hoàn Kiếm, Hà Nội",
            "lat": 21.0298,
            "lng": 105.8535,
            "category": "RESTAURANT",
            "rating": 4.5,
            "price_level": 1,
        },
        {
            "place_id": "ChIJ_hn_van_mieu_quoc_tu_giam",
            "name": "Văn Miếu - Quốc Tử Giám",
            "address": "58 Quốc Tử Giám, Đống Đa, Hà Nội",
            "lat": 21.0276,
            "lng": 105.8355,
            "category": "ATTRACTION",
            "rating": 4.7,
            "price_level": 1,
        },
        {
            "place_id": "ChIJ_hn_bun_cha_huong_lien",
            "name": "Bún Chả Hương Liên",
            "address": "24 Lê Văn Hưu, Hai Bà Trưng, Hà Nội",
            "lat": 21.0181,
            "lng": 105.8527,
            "category": "RESTAURANT",
            "rating": 4.3,
            "price_level": 1,
        },
        {
            "place_id": "ChIJ_hn_metropole_hotel",
            "name": "Sofitel Legend Metropole Hanoi",
            "address": "15 Ngô Quyền, Hoàn Kiếm, Hà Nội",
            "lat": 21.0255,
            "lng": 105.8561,
            "category": "HOTEL",
            "rating": 4.8,
            "price_level": 4,
        },
    ],
    "TP.HCM": [
        {
            "place_id": "ChIJ_hcm_ben_thanh_market",
            "name": "Chợ Bến Thành",
            "address": "Lê Lợi, Bến Thành, Quận 1, TP.HCM",
            "lat": 10.7725,
            "lng": 106.6980,
            "category": "ATTRACTION",
            "rating": 4.4,
            "price_level": 1,
        },
        {
            "place_id": "ChIJ_hcm_dinh_doc_lap",
            "name": "Dinh Độc Lập",
            "address": "135 Nam Kỳ Khởi Nghĩa, Quận 1, TP.HCM",
            "lat": 10.7770,
            "lng": 106.6953,
            "category": "ATTRACTION",
            "rating": 4.6,
            "price_level": 1,
        },
        {
            "place_id": "ChIJ_hcm_cuc_gach_quan",
            "name": "Cục Gạch Quán",
            "address": "10 Đặng Tất, Tân Định, Quận 1, TP.HCM",
            "lat": 10.7905,
            "lng": 106.6902,
            "category": "RESTAURANT",
            "rating": 4.5,
            "price_level": 2,
        },
        {
            "place_id": "ChIJ_hcm_the_workshop_coffee",
            "name": "The Workshop Coffee",
            "address": "27 Ngô Đức Kế, Bến Nghé, Quận 1, TP.HCM",
            "lat": 10.7745,
            "lng": 106.7042,
            "category": "CAFE",
            "rating": 4.6,
            "price_level": 2,
        },
        {
            "place_id": "ChIJ_hcm_hum_vegetarian",
            "name": "Hum Garden Vegetarian",
            "address": "32 Đường D10, Thảo Điền, Thủ Đức, TP.HCM",
            "lat": 10.8058,
            "lng": 106.7347,
            "category": "RESTAURANT",
            "rating": 4.7,
            "price_level": 3,
        },
        {
            "place_id": "ChIJ_hcm_rex_hotel_saigon",
            "name": "Rex Hotel Saigon",
            "address": "141 Nguyễn Huệ, Bến Nghé, Quận 1, TP.HCM",
            "lat": 10.7756,
            "lng": 106.7016,
            "category": "HOTEL",
            "rating": 4.5,
            "price_level": 3,
        },
    ],
    "Bangkok": [
        {
            "place_id": "ChIJ_bkk_grand_palace",
            "name": "The Grand Palace Bangkok",
            "address": "Phra Borom Maha Ratchawang, Phra Nakhon, Bangkok",
            "lat": 13.7500,
            "lng": 100.4913,
            "category": "ATTRACTION",
            "rating": 4.6,
            "price_level": 2,
        },
        {
            "place_id": "ChIJ_bkk_wat_arun",
            "name": "Wat Arun Ratchawararam",
            "address": "158 Thanon Wang Doem, Bangkok Yai, Bangkok",
            "lat": 13.7437,
            "lng": 100.4888,
            "category": "ATTRACTION",
            "rating": 4.7,
            "price_level": 1,
        },
        {
            "place_id": "ChIJ_bkk_thipsamai_padthai",
            "name": "Thipsamai Padthai Pratu Phi",
            "address": "313 Maha Chai Rd, Samran Rat, Phra Nakhon, Bangkok",
            "lat": 13.7528,
            "lng": 100.5048,
            "category": "RESTAURANT",
            "rating": 4.4,
            "price_level": 2,
        },
        {
            "place_id": "ChIJ_bkk_factory_coffee",
            "name": "Factory Coffee Bangkok",
            "address": "49 Phaya Thai Rd, Ratchathewi, Bangkok",
            "lat": 13.7568,
            "lng": 100.5345,
            "category": "CAFE",
            "rating": 4.6,
            "price_level": 2,
        },
        {
            "place_id": "ChIJ_bkk_iconsiam_mall",
            "name": "ICONSIAM",
            "address": "299 Charoen Nakhon Rd, Khlong San, Bangkok",
            "lat": 13.7267,
            "lng": 100.5105,
            "category": "ATTRACTION",
            "rating": 4.7,
            "price_level": 2,
        },
        {
            "place_id": "ChIJ_bkk_chatrium_riverside",
            "name": "Chatrium Hotel Riverside Bangkok",
            "address": "28 Charoen Krung Rd, Bang Kho Laem, Bangkok",
            "lat": 13.7114,
            "lng": 100.5108,
            "category": "HOTEL",
            "rating": 4.6,
            "price_level": 3,
        },
    ],
    "Singapore": [
        {
            "place_id": "ChIJ_sg_gardens_by_the_bay",
            "name": "Gardens by the Bay",
            "address": "18 Marina Gardens Dr, Singapore 018953",
            "lat": 1.2816,
            "lng": 103.8636,
            "category": "ATTRACTION",
            "rating": 4.7,
            "price_level": 2,
        },
        {
            "place_id": "ChIJ_sg_marina_bay_sands",
            "name": "Marina Bay Sands SkyPark",
            "address": "10 Bayfront Ave, Singapore 018956",
            "lat": 1.2834,
            "lng": 103.8607,
            "category": "HOTEL",
            "rating": 4.7,
            "price_level": 4,
        },
        {
            "place_id": "ChIJ_sg_maxwell_food_centre",
            "name": "Maxwell Food Centre",
            "address": "1 Kadayanallur St, Singapore 069184",
            "lat": 1.2804,
            "lng": 103.8448,
            "category": "RESTAURANT",
            "rating": 4.4,
            "price_level": 1,
        },
        {
            "place_id": "ChIJ_sg_tiong_bahru_bakery",
            "name": "Tiong Bahru Bakery",
            "address": "56 Eng Hoon St, #01-70, Singapore 160056",
            "lat": 1.2848,
            "lng": 103.8336,
            "category": "CAFE",
            "rating": 4.4,
            "price_level": 2,
        },
        {
            "place_id": "ChIJ_sg_national_gallery",
            "name": "National Gallery Singapore",
            "address": "1 St Andrew's Rd, Singapore 178957",
            "lat": 1.2903,
            "lng": 103.8515,
            "category": "ATTRACTION",
            "rating": 4.7,
            "price_level": 2,
        },
        {
            "place_id": "ChIJ_sg_lau_pa_sat",
            "name": "Lau Pa Sat Hawker Centre",
            "address": "18 Raffles Quay, Singapore 048582",
            "lat": 1.2807,
            "lng": 103.8505,
            "category": "RESTAURANT",
            "rating": 4.4,
            "price_level": 1,
        },
    ],
}

# 20 mẫu kịch bản du lịch đa dạng (20 x 5 thành phố = 100 prompts)
_SCENARIO_TEMPLATES: List[tuple[str, str]] = [
    ("cultural_highlights", "Lên lịch trình khám phá văn hóa 2N1Đ tại {city}"),
    ("foodie_tour", "Gợi ý tour ẩm thực địa phương đặc sắc 1 ngày ở {city}"),
    ("vegetarian_group", "Nhóm có 2 người ăn chay, lên lịch ăn uống và tham quan tại {city}"),
    (
        "rainy_indoor_backup",
        "Trời mưa to ở {city}, tìm các địa điểm trong nhà và quán cafe gần nhau",
    ),
    ("budget_backpacker", "Du lịch tiết kiệm 3N2Đ tại {city} ngân sách dưới 3 triệu/người"),
    ("luxury_weekend", "Kỳ nghỉ cuối tuần cao cấp 2N1Đ cho nhóm bạn thân tại {city}"),
    ("coffee_and_chill", "Lịch trình nhẹ nhàng gồm quán cafe đẹp và điểm check-in ở {city}"),
    ("family_friendly", "Lịch trình gia đình có trẻ nhỏ và người lớn tuổi tại {city}"),
    ("sunrise_to_sunset", "Lịch trình 1 ngày từ bình minh tới hoàng hôn tại {city}"),
    ("workation_team", "Lịch trình team building kết hợp quán cafe làm việc ở {city}"),
    ("no_spicy_diet", "Nhóm không ăn cay và dị ứng đậu phộng, lập kế hoạch ăn chơi ở {city}"),
    ("architecture_walk", "Tuyến đi bộ ngắm kiến trúc và di tích lịch sử tại {city}"),
    ("street_food_evening", "Khám phá ẩm thực đường phố buổi tối và chợ đêm ở {city}"),
    ("photo_lovers", "Lịch trình săn ảnh đẹp và góc ngắm toàn cảnh tại {city}"),
    ("short_layover", "Quá cảnh 8 tiếng tại {city}, gợi ý 3 điểm gần trung tâm nhất"),
    ("couple_getaway", "Kế hoạch du lịch lãng mạn 2 ngày tại {city}"),
    ("first_time_visitor", "Lần đầu đến {city}, đề xuất 3 địa điểm không thể bỏ lỡ"),
    ("group_consensus_mix", "Nhóm 6 người vừa thích ăn ngon vừa thích tham quan ở {city}"),
    ("eco_and_nature", "Trải nghiệm không gian xanh, công viên và biển/sông tại {city}"),
    (
        "english_itinerary",
        "Plan a verified 2-day group itinerary in {city} with local food and coffee",
    ),
]


class BenchmarkPromptCase(BaseModel):
    """Một test prompt trong bộ 100 prompts kèm danh sách ứng viên POI để xác thực."""

    prompt_id: str
    city: str
    scenario: str
    prompt_text: str
    candidates: List[PlaceCandidateInput]


class CityBenchmarkMetrics(BaseModel):
    """Chỉ số xác thực riêng cho từng thành phố."""

    city: str
    prompts: int
    total_candidates: int
    verified_candidates: int
    verification_rate: float


class GroundingBenchmarkReport(BaseModel):
    """Báo cáo tổng hợp kết quả Grounding Benchmark (TASK-413)."""

    mode: str
    total_prompts: int
    total_real_candidates: int
    verified_real_candidates: int
    verification_rate: float
    adversarial_fake_candidates: int
    hallucinated_accepted: int
    hallucination_rate: float
    avg_latency_ms: float
    per_city: Dict[str, CityBenchmarkMetrics] = Field(default_factory=dict)
    passed: bool


def build_100_benchmark_prompts() -> List[BenchmarkPromptCase]:
    """Sinh đúng 100 test prompts đa dạng (20 kịch bản x 5 thành phố, mỗi prompt 3 POIs)."""
    cases: List[BenchmarkPromptCase] = []
    idx = 1
    for city, catalog in _GROUNDED_CITY_CATALOG.items():
        n_places = len(catalog)
        for s_idx, (scenario, template) in enumerate(_SCENARIO_TEMPLATES):
            chosen = [catalog[(s_idx + offset) % n_places] for offset in range(3)]
            candidates = [
                PlaceCandidateInput(
                    place_name=item["name"],
                    place_ref_id=item["place_id"],
                    address=item["address"],
                    destination=city,
                    category=item["category"],
                    lat=item["lat"],
                    lng=item["lng"],
                    visit_start=DEFAULT_VISIT_START,
                    visit_end=DEFAULT_VISIT_END,
                )
                for item in chosen
            ]
            cases.append(
                BenchmarkPromptCase(
                    prompt_id=f"PROMPT-{idx:03d}",
                    city=city,
                    scenario=scenario,
                    prompt_text=template.format(city=city),
                    candidates=candidates,
                )
            )
            idx += 1
    return cases


def build_adversarial_hallucination_candidates() -> List[PlaceCandidateInput]:
    """Sinh 20 ứng viên địa điểm ảo (tên bịa, place_id giả, lệch GPS) để kiểm chứng 0% lọt lưới."""
    cities = list(_GROUNDED_CITY_CATALOG.keys())
    fake_candidates: List[PlaceCandidateInput] = []
    for i in range(20):
        city = cities[i % len(cities)]
        if i % 4 == 0:
            # Tên quán bịa hoàn toàn
            fake_candidates.append(
                PlaceCandidateInput(
                    place_name=f"Nhà hàng Ảo Giác Quantum #{i + 1}",
                    place_ref_id=f"fake_id_{i + 1}",
                    destination=city,
                    category="RESTAURANT",
                    lat=16.05,
                    lng=108.24,
                    visit_start=DEFAULT_VISIT_START,
                    visit_end=DEFAULT_VISIT_END,
                )
            )
        elif i % 4 == 1:
            # Place ID giả dạng synthetic ("unknown" / "gmaps_place")
            fake_candidates.append(
                PlaceCandidateInput(
                    place_name=f"Skyline Phantom Lounge {city} {i + 1}",
                    place_ref_id="unknown",
                    destination=city,
                    category="CAFE",
                    visit_start=DEFAULT_VISIT_START,
                    visit_end=DEFAULT_VISIT_END,
                )
            )
        elif i % 4 == 2:
            # Tên thật nhưng tọa độ bịa lệch > 500km (sai thành phố)
            real_item = _GROUNDED_CITY_CATALOG[city][0]
            fake_candidates.append(
                PlaceCandidateInput(
                    place_name=real_item["name"],
                    place_ref_id=real_item["place_id"],
                    destination=city,
                    category=real_item["category"],
                    lat=0.0,
                    lng=0.0,
                    visit_start=DEFAULT_VISIT_START,
                    visit_end=DEFAULT_VISIT_END,
                )
            )
        else:
            # Tên địa điểm tưởng tượng không có tọa độ
            fake_candidates.append(
                PlaceCandidateInput(
                    place_name=f"Bảo tàng Rồng Vô Hình Atlantis {i + 1}",
                    place_ref_id=None,
                    destination=city,
                    category="ATTRACTION",
                    visit_start=DEFAULT_VISIT_START,
                    visit_end=DEFAULT_VISIT_END,
                )
            )
    return fake_candidates


class FixtureGooglePlacesService(GooglePlacesService):
    """Adapter GooglePlacesService deterministic dựa trên danh mục địa điểm thật 5 thành phố."""

    def __init__(self, catalog: Dict[str, List[Dict[str, Any]]] | None = None) -> None:
        self._by_id: Dict[str, POIItem] = {}
        self._all_items: List[POIItem] = []
        source = catalog or _GROUNDED_CITY_CATALOG
        for items in source.values():
            for raw in items:
                poi = POIItem(
                    place_id=raw["place_id"],
                    name=raw["name"],
                    address=raw["address"],
                    lat=raw["lat"],
                    lng=raw["lng"],
                    category=raw["category"],
                    rating=raw.get("rating", 4.5),
                    price_level=raw.get("price_level", 1),
                    open_now=True,
                    metadata={"weekday_hours": list(_WEEKDAY_HOURS_STANDARD)},
                )
                self._by_id[poi.place_id] = poi
                self._all_items.append(poi)

    async def get_place_details(self, place_id: str) -> PlaceDetailResponse:
        poi = self._by_id.get(place_id)
        if poi is None:
            raise PlaceNotFoundError(f"Place '{place_id}' not found in benchmark catalog.")
        return PlaceDetailResponse(place=poi, source="google_places_benchmark", cached=True)

    async def search_places(
        self,
        keyword: str,
        category: Optional[str] = None,
        lat: Optional[float] = None,
        lng: Optional[float] = None,
        radius: int = 5000,
        open_now: Optional[bool] = None,
        page_size: int = 10,
    ) -> PlaceSearchResponse:
        norm_kw = normalize_place_text(keyword)
        matches = [
            item
            for item in self._all_items
            if norm_kw in normalize_place_text(item.name)
            or normalize_place_text(item.name) in norm_kw
        ]
        return PlaceSearchResponse(
            results=matches[:page_size],
            total=len(matches[:page_size]),
            source="google_places_benchmark",
            cached=True,
        )


class FixtureOSMNominatimClient(OSMNominatimClient):
    """Adapter OSMNominatimClient deterministic phục vụ cross-check trong CI/offline."""

    def __init__(self, catalog: Dict[str, List[Dict[str, Any]]] | None = None) -> None:
        self._matches: List[OSMPlaceMatch] = []
        source = catalog or _GROUNDED_CITY_CATALOG
        for idx, items in enumerate(source.values(), start=1):
            for j, raw in enumerate(items, start=1):
                self._matches.append(
                    OSMPlaceMatch(
                        osm_id=f"osm:node:{idx * 1000 + j}",
                        name=raw["name"],
                        display_name=f"{raw['name']}, {raw['address']}",
                        lat=raw["lat"],
                        lng=raw["lng"],
                        opening_hours="Mo-Su 07:00-22:00",
                    )
                )

    async def search_place(
        self,
        query: str,
        lat: Optional[float] = None,
        lng: Optional[float] = None,
        radius_km: float = 5.0,
        limit: int = 5,
    ) -> List[OSMPlaceMatch]:
        norm_q = normalize_place_text(query)
        found = [
            m
            for m in self._matches
            if normalize_place_text(m.name) in norm_q or norm_q in normalize_place_text(m.name)
        ]
        return found[:limit]


async def run_grounding_benchmark(
    *,
    live: bool = False,
    max_concurrency: int = 10,
    prompts: Optional[Sequence[BenchmarkPromptCase]] = None,
    fake_candidates: Optional[Sequence[PlaceCandidateInput]] = None,
) -> GroundingBenchmarkReport:
    """
    Thực thi toàn bộ 100 Prompts Grounding Benchmark qua `MapVerifierService`.
    - `live=False`: chạy deterministic qua `FixtureGooglePlacesService` + `FixtureOSMNominatimClient`.
    - `live=True`: gọi trực tiếp Google Places API & OpenStreetMap thật.
    """
    prompt_list = list(prompts) if prompts is not None else build_100_benchmark_prompts()
    fake_list = (
        list(fake_candidates)
        if fake_candidates is not None
        else build_adversarial_hallucination_candidates()
    )

    if live:
        verifier = MapVerifierService(
            places_service=GooglePlacesService(),
            osm_client=OSMNominatimClient(),
            require_verified_hours=False,
        )
    else:
        verifier = MapVerifierService(
            places_service=FixtureGooglePlacesService(),
            osm_client=FixtureOSMNominatimClient(),
            require_verified_hours=True,
        )

    semaphore = asyncio.Semaphore(max(1, max_concurrency))
    latencies_ms: List[float] = []

    async def _verify_timed(candidate: PlaceCandidateInput) -> PlaceVerificationResult:
        async with semaphore:
            t0 = time.perf_counter()
            res = await verifier.verify_place(candidate)
            latencies_ms.append((time.perf_counter() - t0) * 1000.0)
            return res

    # 1. Xác thực toàn bộ ứng viên của 100 prompts theo từng thành phố
    city_totals: Dict[str, List[int]] = {}  # city -> [prompts, total_candidates, verified]
    real_tasks: List[tuple[str, asyncio.Task[PlaceVerificationResult]]] = []

    for case in prompt_list:
        stats = city_totals.setdefault(case.city, [0, 0, 0])
        stats[0] += 1
        stats[1] += len(case.candidates)
        for cand in case.candidates:
            real_tasks.append((case.city, asyncio.create_task(_verify_timed(cand))))

    real_results = await asyncio.gather(*(task for _, task in real_tasks))

    total_real = len(real_results)
    verified_real = 0
    for (city, _), res in zip(real_tasks, real_results):
        if (
            res.is_verified
            and res.status == VerificationStatus.VERIFIED
            and is_valid_place_id(res.verified_place_id)
        ):
            verified_real += 1
            city_totals[city][2] += 1

    # 2. Chạy bộ đối kháng 20 địa điểm ảo -> bắt buộc 0% lọt qua
    fake_results = await asyncio.gather(*(_verify_timed(cand) for cand in fake_list))
    hallucinated_accepted = sum(1 for r in fake_results if r.is_verified)

    verification_rate = round(verified_real / total_real, 4) if total_real else 0.0
    hallucination_rate = (
        round(hallucinated_accepted / len(fake_results), 4) if fake_results else 0.0
    )
    avg_latency_ms = round(sum(latencies_ms) / len(latencies_ms), 2) if latencies_ms else 0.0

    per_city = {
        city: CityBenchmarkMetrics(
            city=city,
            prompts=vals[0],
            total_candidates=vals[1],
            verified_candidates=vals[2],
            verification_rate=round(vals[2] / vals[1], 4) if vals[1] else 0.0,
        )
        for city, vals in city_totals.items()
    }

    passed = (
        len(prompt_list) == 100
        and verification_rate >= MIN_VERIFICATION_RATE
        and hallucinated_accepted <= MAX_HALLUCINATED_ACCEPTED
    )

    return GroundingBenchmarkReport(
        mode="live" if live else "offline_deterministic",
        total_prompts=len(prompt_list),
        total_real_candidates=total_real,
        verified_real_candidates=verified_real,
        verification_rate=verification_rate,
        adversarial_fake_candidates=len(fake_results),
        hallucinated_accepted=hallucinated_accepted,
        hallucination_rate=hallucination_rate,
        avg_latency_ms=avg_latency_ms,
        per_city=per_city,
        passed=passed,
    )


def _format_report_table(report: GroundingBenchmarkReport) -> str:
    lines = [
        "=== TripMate AI Grounding Benchmark Report (TASK-413) ===",
        f"Mode:                  {report.mode}",
        f"Total Prompts:         {report.total_prompts}",
        f"Verified POIs:         {report.verified_real_candidates}/{report.total_real_candidates} "
        f"({report.verification_rate * 100:.2f}% | target >= 98.00%)",
        f"Fake POIs Accepted:    {report.hallucinated_accepted}/{report.adversarial_fake_candidates} "
        f"({report.hallucination_rate * 100:.2f}% | target == 0.00%)",
        f"Avg Verify Latency:    {report.avg_latency_ms:.2f} ms",
        f"KPI Verdict:           {'PASS' if report.passed else 'FAIL'}",
        "--- Per-City Breakdown ---",
    ]
    for city, m in report.per_city.items():
        lines.append(
            f"  - {city:10s}: {m.prompts} prompts | "
            f"{m.verified_candidates}/{m.total_candidates} verified ({m.verification_rate * 100:.2f}%)"
        )
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Run TripMate AI 100-Prompt Grounding Benchmark (TASK-413)."
    )
    parser.add_argument(
        "--live",
        action="store_true",
        help="Query live Google Places API & OpenStreetMap instead of deterministic catalog.",
    )
    parser.add_argument(
        "--concurrency",
        type=int,
        default=10,
        help="Maximum concurrent MapVerifier checks (default: 10).",
    )
    parser.add_argument(
        "--json-out",
        type=str,
        default="",
        help="Optional path to save full JSON benchmark report.",
    )
    args = parser.parse_args()

    report = asyncio.run(run_grounding_benchmark(live=args.live, max_concurrency=args.concurrency))
    print(_format_report_table(report))

    if args.json_out:
        out_path = Path(args.json_out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(report.model_dump_json(indent=2), encoding="utf-8")
        print(f"Saved JSON report to: {out_path}")

    return 0 if report.passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
