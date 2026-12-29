# hotel-api

Thư viện Python dạng module, gọn nhẹ, thiết kế sẵn để gắn trực tiếp vào mọi dự án backend (**FastAPI, Django, Flask, AI Agent, script tổng hợp giá**), hỗ trợ tìm kiếm & đối chiếu khách sạn trên **11 nền tảng OTA lớn tại Việt Nam và toàn cầu**.

---

## 1. Kiến trúc & Điểm nổi bật

`hotel-api` hoạt động theo **kiến trúc 2 tầng** (có thể dùng độc lập hoặc kết hợp):

1. **Tầng HTTP siêu nhẹ (`curl_cffi`, không cần trình duyệt, phản hồi ~0.5–2 giây)**:
   - **Google Hotels** *(dùng chung CSDL địa điểm & review thật với **Google Maps**, kèm review Tripadvisor/Booking/Agoda/Trip.com và link đối chiếu OTA)*
   - **Agoda** *(tìm kiếm GraphQL, danh sách từng loại phòng & số phòng còn trống, review thật)*
   - **Airbnb** *(căn hộ, homestay, villa toàn cầu)*
   - **iVIVU.com** *(khách sạn & resort Việt Nam + các điểm Châu Á lớn như Tokyo, Bangkok, Singapore, Bali, Seoul)*
   - **Trip.com** *(SSR + tự fallback CloakBrowser nếu bị CAPTCHA)*
2. **Tầng Headless Browser (`CloakBrowser` vượt DataDome/Cloudflare/PerimeterX, tự động fallback `Playwright`)**:
   - **Traveloka** *(bootstrap phiên UI + gọi in-page API phân trang, server-side filter/sort, phòng còn trống & review)*
   - **Booking.com** *(server-side `nflt` filter, bảng phòng chi tiết & review phân trang)*
   - **Expedia** & **Hotels.com** *(search, phân trang, phòng & review)*
   - **TripAdvisor** *(tìm theo khu vực, tiện ích & review phân trang)*
   - **Agoda Browser** *(bản headless dự phòng song song với bản HTTP)*
   - Hỗ trợ **`shared_browser=True`** trên `AsyncHotelClient`: chỉ mở **1 phiên CloakBrowser duy nhất** và chạy song song nhiều OTA trên nhiều tab cô lập (giới hạn bằng `max_concurrent_tabs`).

> **Lazy-import tuyệt đối**: `cloakbrowser` và `playwright` chỉ được import bên trong hàm khi gọi provider headless. Dự án chỉ dùng nhóm HTTP chỉ cần đúng 2 thư viện `curl_cffi` và `pydantic`.

---

## 2. Bảng đặc tả 11 Provider

| Provider | Alias | Phạm vi | Engine | Search & Giá | Phòng còn trống | Chi tiết (SĐT/Web) | Review thật |
|---|---|---|---|---|---|---|---|
| `google_hotels` | `google` | Toàn cầu + VN | HTTP | Có | — | Có (SĐT, web, link OTA) | Có (Google Maps + Tripadvisor + OTA) |
| `agoda` | — | Toàn cầu + VN | HTTP | Có | Có (kèm số phòng còn) | Có | Có |
| `airbnb` | — | Toàn cầu + VN | HTTP | Có | — | Có | — |
| `ivivu` | — | VN + Châu Á | HTTP | Có | Có (SSR) | Có (SĐT, địa chỉ) | Có (SSR) |
| `trip_com` | `trip` | Toàn cầu + VN | HTTP + Browser fallback | Có | — | — | — |
| `traveloka` | — | VN + ĐNÁ + Toàn cầu | CloakBrowser / Playwright | Có (in-page API) | Có (kèm số phòng còn) | Có | Có |
| `booking` | `booking.com` | Toàn cầu + VN | CloakBrowser / Playwright | Có (`nflt` filter) | Có | Có | Có |
| `expedia` | — | Toàn cầu + VN | CloakBrowser / Playwright | Có | Có | Có | Có |
| `hotels_com` | `hotels` | Toàn cầu + VN | CloakBrowser / Playwright | Có | Có | Có | Có |
| `tripadvisor` | — | Toàn cầu + VN | CloakBrowser / Playwright | Có | — | Có (tiện ích) | Có |
| `agoda_browser` | — | Toàn cầu + VN | CloakBrowser / Playwright | Có | Có | Có | Có |

---

## 3. Cài đặt & Cấu hình (Installation & Setup)

### Gắn vào dự án khác

```bash
# Bản nhẹ (chỉ dùng 5 nguồn HTTP: google_hotels, agoda, airbnb, ivivu, trip_com)
pip install -e D:\LT\hotel_api

# Bản đầy đủ (thêm CloakBrowser + Playwright cho Traveloka, Booking, Expedia, Hotels.com, TripAdvisor)
pip install -e "D:\LT\hotel_api[browser]"

# Kèm pytest để chạy test
pip install -e "D:\LT\hotel_api[browser,dev]"
```

### Biến môi trường (dùng với `HotelClient.from_env()` / `AsyncHotelClient.from_env()`)

Đặt trong `.env` hoặc biến môi trường hệ thống:

```env
# Bắt buộc nếu dùng CloakBrowser (lấy key miễn phí tại https://cloakbrowser.dev/free)
CLOAKBROWSER_LICENSE_KEY=your_key_here
CLOAKBROWSER_CACHE_DIR=D:\LT\hotel_api\traveloka_api\.cloakbrowser
CLOAKBROWSER_ENV_FILE=.env

# Tùy chọn cấu hình chung cho production
HOTEL_API_BROWSER_ENGINE=auto      # auto | cloakbrowser | playwright
HOTEL_API_HEADLESS=1               # 1 = chạy ngầm, 0 = hiện cửa sổ trình duyệt
HOTEL_API_MAX_TABS=4               # số tab song song tối đa trên 1 phiên browser
HOTEL_API_MAX_BROWSER_SESSIONS=1   # số phiên browser đồng thời tối đa (1 = an toàn cho CloakBrowser free)
HOTEL_API_TIMEOUT=25.0             # timeout HTTP (giây)
HOTEL_API_CACHE_TTL=300.0          # TTL cache trong RAM (giây)
HOTEL_API_REDIS_URL=               # VD: redis://localhost:6379/0 (tùy chọn, dùng khi chạy nhiều worker)
HOTEL_API_PROXY=                   # VD: http://user:pass@host:port (khuyến nghị khi deploy lên VPS/Cloud)
```

---

## 4. Hướng dẫn sử dụng chi tiết (How to Use)

### 4.1. Tìm kiếm theo địa điểm + Lọc + Gộp trùng + Xếp hạng chất lượng + Đối chiếu từng nguồn

Hỗ trợ nhóm đông người (`adults` tới `100`, `children` tới `50`, `rooms` tới `30`), lọc nhiều tiêu chí, gộp trùng giữa các OTA (`deduplicate=True`), xếp hạng theo `quality_score` (`sort_by="quality_desc"`), và làm giàu dữ liệu sâu (`enrich=True`) trả đủ **phòng còn trống, SĐT, website, bảng điểm từng nguồn (`sources`), 10 link đặt phòng OTA (`offers`), và review thật (`reviews`)**.

```python
from hotel_api import HotelClient, SearchFilter, SearchQuery

with HotelClient.from_env() as client:
    query = SearchQuery(
        destination="Da Nang",     # Dùng được cho mọi thành phố VN & toàn cầu (VD: "Tokyo", "Paris", "Bangkok")
        check_in="2027-01-15",
        check_out="2027-01-17",
        adults=4,                  # Hỗ trợ nhóm đông: 4, 5, 20, 50+ người
        children=1,
        rooms=2,
        currency="VND",
        locale="vi-vn",
        limit=20,                  # None hoặc fetch_all=True để lấy không giới hạn
        sort_by="quality_desc",    # default | price_asc | price_desc | rating_desc | reviews_desc | stars_desc | quality_desc
        filters=SearchFilter(
            min_price=400_000,
            max_price=4_000_000,
            min_stars=3.0,
            min_rating=8.0,        # Tự quy đổi thang /5 sang /10
            min_reviews=50,
            min_sources=1,         # Đặt =2 (kèm deduplicate=True) để chỉ giữ KS được >=2 OTA xác nhận
            property_types=["hotel", "resort"],
            facilities=["BREAKFAST", "POOL"],
            keyword=None,
            exclude_keywords=["Hostel"],
            # Lọc bán kính GPS (tùy chọn):
            # center_lat=16.0544, center_lon=108.2470, max_distance_km=5.0,
            # Hàm lọc Python tùy biến:
            # custom_filter=lambda h: (h.available_rooms or 0) >= 2,
        ),
    )

    resp = client.search_with_status(
        query,
        providers=["google_hotels", "agoda", "airbnb", "ivivu"],  # hoặc preset: "http" | "browser" | "all"
        deduplicate=True,          # Gộp trùng cùng 1 KS giữa các OTA
        merge_similarity=0.75,     # Ngưỡng khớp tên mờ (0.0 - 1.0)
        enrich=True,               # Tự động bổ sung phòng, SĐT, website, 10 link OTA & review thật
        enrich_limit=5,            # Chỉ làm giàu top 5 kết quả đầu để tối ưu tốc độ
        enrich_reviews_limit=5,    # Số review mẫu tối đa mỗi khách sạn
        enrich_sources=None,       # None = mặc định; hoặc ["google_hotels", "agoda"]
    )

    for st in resp.statuses:
        print(f"[{st.provider}] ok={st.ok} count={st.count} cached={st.cached} elapsed={st.elapsed_ms}ms")

    for h in resp.results[:5]:
        print(f"\n{h.name} | Quality={h.quality_score}/100 | Giá tốt nhất={h.price_per_night} {h.currency}/đêm")
        print(f"  SĐT={h.phone} | Web={h.website} | Phòng={len(h.rooms)}")
        # Đối chiếu từng nguồn riêng biệt:
        for src, snap in h.sources.items():
            print(f"  - Nguồn {src}: giá={snap.price_per_night} {snap.currency} | điểm={snap.rating}/{snap.rating_scale} ({snap.review_count})")
        # Đủ 10 link đặt phòng OTA (direct=True là link trang KS thật, direct=False là deep-link điền sẵn ngày/khách):
        for off in h.offers:
            print(f"  - Đặt qua {off.partner} (direct={off.is_direct}): giá={off.price} | {off.url}")
```

### 4.2. Tra cứu sâu 1 khách sạn bất kỳ theo tên (`lookup_hotel`)

Không cần biết trước ID — chỉ cần truyền tên khách sạn + địa điểm, thư viện tự tìm & gộp toàn bộ SĐT, website, địa chỉ, 10 link đặt phòng OTA, bảng giá đối chiếu, danh sách phòng còn trống và review thật từ Google Maps + Tripadvisor + các OTA.

```python
from hotel_api import HotelClient

with HotelClient.from_env() as client:
    detail = client.lookup_hotel(
        "Melia Vinpearl Da Nang Riverfront",
        destination="Da Nang",
        check_in="2027-01-15",
        check_out="2027-01-17",
        adults=4,
        rooms=2,
        providers=["google_hotels", "agoda", "ivivu"],  # Có thể thêm "traveloka", "booking", "tripadvisor"
        reviews_limit=15,
    )

    print("Tên chuẩn:", detail.name)
    print("Địa chỉ  :", detail.address)
    print("SĐT / Web:", detail.phone, detail.website)
    if detail.schedule:
        s = detail.schedule
        print(
            f"Lịch trình: nhận {s.check_in_datetime} -> trả {s.check_out_datetime} "
            f"({s.nights} đêm / {s.total_stay_hours} giờ, còn {s.days_until_check_in} ngày, giờ mặc định={s.is_default_time})"
        )

    print("\n--- Link đặt phòng & giá 10 OTA ---")
    for o in detail.booking_offers:
        print(f"  {o.partner:14s} | direct={o.is_direct} | price={o.price} {o.currency} | {o.url}")

    print("\n--- Danh sách phòng còn trống ---")
    for r in detail.rooms:
        print(f"  - {r.name} | {r.price_per_night} {r.currency} | còn={r.available_rooms} | ăn sáng={r.breakfast_included} | hủy free={r.refundable}")

    if detail.reviews:
        print(f"\n--- Review thật ({detail.reviews.score}/{detail.reviews.scale}, tổng {detail.reviews.count}) ---")
        for rv in detail.reviews.items[:5]:
            print(f"  [{rv.source}] {rv.author} ({rv.date}) {rv.rating}/{rv.scale}: {rv.text}")
```

### 4.3. Chạy song song nhiều OTA Headless trên 1 phiên CloakBrowser (`AsyncHotelClient`)

```python
import asyncio
from hotel_api import AsyncHotelClient, BrowserConfig, SearchQuery

async def main():
    cfg = BrowserConfig(
        engine="auto",
        headless=True,
        humanize=True,
        max_concurrent_tabs=3,
    )
    async with AsyncHotelClient(browser_config=cfg, cache_ttl=300.0) as client:
        q = SearchQuery(
            destination="Đà Nẵng",
            check_in="2027-01-15",
            check_out="2027-01-17",
            adults=2,
            rooms=1,
            limit=10,
            sort_by="quality_desc",
        )
        # shared_browser=True mở 1 CloakBrowser duy nhất chạy song song các tab headless
        # đồng thời chạy nhóm HTTP không block event loop
        resp = await client.search_with_status(
            q,
            providers=["google_hotels", "agoda", "ivivu", "traveloka", "booking", "expedia", "hotels_com", "tripadvisor"],
            shared_browser=True,
            deduplicate=True,
            enrich=True,
            enrich_limit=5,
        )
        print(f"Tổng {len(resp.results)} khách sạn duy nhất trong {resp.total_elapsed_ms} ms")

asyncio.run(main())
```

### 4.4. Các thao tác chuyên biệt (Phòng, Chi tiết, Chỉ lấy Review, Tìm SĐT)

```python
from hotel_api import HotelClient, RoomFilter

with HotelClient.from_env() as client:
    # 1. Lấy danh sách phòng & lọc chỉ lấy phòng có ăn sáng + hủy miễn phí
    rooms = client.get_rooms(
        "33985059",
        provider_name="agoda",       # Hỗ trợ: agoda, traveloka, booking, expedia, hotels_com, ivivu, agoda_browser
        check_in="2027-01-15",
        check_out="2027-01-17",
        adults=2,
        rooms=1,
        room_filter=RoomFilter(breakfast_only=True, refundable_only=True, max_price=2_500_000),
    )

    # 2. Lấy chi tiết trực tiếp theo URL hoặc ID của bất kỳ provider nào
    tvl_detail = client.get_detail("traveloka", "https://www.traveloka.com/vi-vn/hotel/vietnam/...", check_in="2027-01-15", check_out="2027-01-17")
    bk_detail = client.get_detail("booking", "https://www.booking.com/hotel/vn/...", check_in="2027-01-15", check_out="2027-01-17")

    # 3. Chỉ lấy review thật
    gmaps_reviews = client.get_reviews("google_hotels", "ChoI5YLtvoXGzcuLARoNL2cvMTFnZmhkazVxaxAB", limit=20)
    ta_reviews = client.get_reviews("tripadvisor", "https://www.tripadvisor.com.vn/Hotel_Review-...", limit=20)

    # 4. Tìm SĐT, website và link OTA theo tên khách sạn
    contact = client.find_contact("Peninsula Hotel Danang", destination="Da Nang")

    # 5. Tính lịch trình nhận/trả phòng & quy đổi tỷ giá độc lập
    from hotel_api import build_stay_schedule, convert_amount

    sched = build_stay_schedule("2027-01-15", "2027-01-17", check_in_time="15:00", check_out_time="11:30")
    print(sched.check_in_datetime, "->", sched.check_out_datetime, "| tổng giờ:", sched.total_stay_hours)
    print("122 USD ~=", convert_amount(122.0, "USD", "VND"), "VND")
```

### 4.5. Gắn vào Backend FastAPI (Production)

```python
from contextlib import asynccontextmanager
from fastapi import FastAPI, Query
from hotel_api import AsyncHotelClient, SearchFilter, SearchQuery

hotel_client = AsyncHotelClient.from_env()

@asynccontextmanager
async def lifespan(app: FastAPI):
    yield
    await hotel_client.close()

app = FastAPI(lifespan=lifespan)

@app.get("/api/hotels/search")
async def search_hotels(
    destination: str,
    check_in: str,
    check_out: str,
    adults: int = 2,
    children: int = 0,
    rooms: int = 1,
    min_price: float | None = None,
    max_price: float | None = None,
    min_rating: float | None = None,
    sort_by: str = "quality_desc",
    mode: str = Query("http", pattern="^(http|browser|all)$"),
    enrich: bool = False,
):
    q = SearchQuery(
        destination=destination,
        check_in=check_in,
        check_out=check_out,
        adults=adults,
        children=children,
        rooms=rooms,
        sort_by=sort_by,  # type: ignore[arg-type]
        filters=SearchFilter(min_price=min_price, max_price=max_price, min_rating=min_rating),
    )
    resp = await hotel_client.search_with_status(
        q,
        providers=mode,
        deduplicate=True,
        enrich=enrich,
        enrich_limit=5,
        shared_browser=True,
    )
    return resp.model_dump(mode="json")

@app.get("/api/hotels/lookup")
async def lookup_hotel(hotel_name: str, destination: str = "", check_in: str | None = None, check_out: str | None = None, adults: int = 2, rooms: int = 1):
    detail = await hotel_client.lookup_hotel(
        hotel_name,
        destination=destination,
        check_in=check_in,
        check_out=check_out,
        adults=adults,
        rooms=rooms,
    )
    return detail.model_dump(mode="json")
```

---

## 5. Đặc tả Schema / Data Models (Pydantic v2)

Toàn bộ model đều kế thừa `pydantic.BaseModel`, hỗ trợ `.model_dump()` và `.model_dump(mode="json")` trực tiếp:

| Model | Các trường chính |
|---|---|
| `SearchQuery` | `destination`, `check_in` (`YYYY-MM-DD`), `check_out`, `adults` (`1–100`), `children` (`0–50`), `rooms` (`1–30`), `currency`, `locale`, `page`, `limit` (`None` = lấy hết), `max_pages`, `fetch_all`, `sort_by`, `filters`, `nights` *(computed)* |
| `SearchFilter` | `min_price`, `max_price`, `min_total_price`, `max_total_price`, `min_stars`, `max_stars`, `min_rating` *(thang /10)*, `min_reviews`, `available_only`, `min_available_rooms`, `keyword`, `exclude_keywords`, `property_types`, `facilities`, `center_lat`, `center_lon`, `max_distance_km`, `min_sources`, `custom_filter` |
| `RoomFilter` | `available_only`, `breakfast_only`, `refundable_only`, `max_price`, `keyword`, `custom_filter` |
| `BrowserConfig` | `engine` (`auto`/`cloakbrowser`/`playwright`), `headless`, `humanize`, `license_key`, `cache_dir`, `env_file`, `proxy`, `viewport_width`, `viewport_height`, `timeout_ms`, `max_concurrent_tabs`, `max_browser_sessions` |
| `StaySchedule` | `check_in_date`, `check_out_date`, `nights`, `check_in_time`, `check_out_time`, `check_in_datetime`, `check_out_datetime`, `total_stay_hours`, `days_until_check_in`, `is_default_time` |
| `HotelListing` | `provider`, `hotel_id`, `name`, `address`, `latitude`, `longitude`, `star_rating`, `price_per_night`, `total_price`, `original_price`, `currency`, `is_available`, `available_rooms`, `booking_url`, `phone`, `website`, `rating`, `rating_scale`, `review_count`, `image_url`, `offers: list[BookingOffer]`, `sources: dict[str, SourceSnapshot]`, `quality_score`, `rooms: list[RoomOffer]`, `reviews: ReviewSummary`, `amenities: list[str]`, `check_in_time`, `check_out_time`, `schedule: StaySchedule` |
| `SourceSnapshot` | `provider`, `hotel_id`, `name`, `price_per_night`, `total_price`, `currency`, `rating`, `rating_scale`, `review_count`, `star_rating`, `is_available`, `available_rooms`, `booking_url` |
| `BookingOffer` | `partner`, `url`, `price`, `currency`, `is_direct` (`True` = link trang khách sạn trực tiếp, `False` = deep-link tìm kiếm đã điền sẵn ngày/khách) |
| `RoomOffer` | `name`, `available_rooms`, `is_available`, `price_per_night`, `total_price`, `currency`, `refundable`, `breakfast_included` |
| `ReviewSummary` | `score`, `scale`, `count`, `highlights`, `items: list[ReviewItem]` |
| `ReviewItem` | `source`, `author`, `author_url`, `rating`, `scale`, `date`, `title`, `room_type`, `text` |
| `HotelDetail` | `provider`, `hotel_id`, `name`, `address`, `phone`, `website`, `booking_url`, `booking_offers`, `sources`, `rooms`, `reviews`, `amenities`, `check_in_time`, `check_out_time`, `schedule: StaySchedule` |
| `SearchResponse` | `results: list[HotelListing]`, `statuses: list[ProviderStatus]`, `total_elapsed_ms` |
| `ProviderStatus` | `provider`, `ok`, `count`, `cached`, `elapsed_ms`, `error` |

---

## 6. Cấu trúc thư viện

```text
hotel_api/
├── __init__.py            # Public API exports
├── async_client.py        # AsyncHotelClient + shared-browser multi-tab runner
├── browser.py             # BrowserConfig, CloakBrowser/Playwright lazy launcher, CAPTCHA & money helpers
├── cache.py               # Thread-safe TTLCache, CacheBackend protocol & RedisCache
├── client.py              # HotelClient (search, search_with_status, enrich_listings, lookup_hotel, get_rooms, get_detail, get_reviews, find_contact, inspect_hotel)
├── currency.py            # Quy đổi tỷ giá chéo USD/VND/EUR/... khi lọc, sort & gộp giá
├── filters.py             # SearchFilter, RoomFilter, merge_listings, compute_quality_score, build_all_ota_offers
├── http_client.py         # Thread-local curl_cffi wrapper with retry
├── models.py              # Pydantic v2 schemas
├── schedule.py            # StaySchedule, bóc giờ nhận/trả phòng & tính tổng giờ lưu trú
└── providers/
    ├── base.py
    ├── google_hotels.py   # Google Hotels / Google Maps + review RPC (ocp93e)
    ├── agoda.py           # Agoda HTTP GraphQL + rooms + reviews
    ├── agoda_query_template.json
    ├── airbnb.py          # Airbnb SSR StaysSearch + StaysPdpSections
    ├── ivivu.py           # iVIVU Angular SSR JSON
    ├── trip_com.py        # Trip.com SSR + headless fallback
    ├── traveloka.py       # Traveloka CloakBrowser + in-page API + rooms + reviews
    ├── booking.py         # Booking.com CloakBrowser/Playwright + nflt + rooms + reviews
    ├── expedia.py         # ExpediaProvider + HotelsComProvider
    ├── tripadvisor.py     # TripAdvisorProvider
    └── agoda_browser.py   # AgodaBrowserProvider
```

---

## 7. Khuyến nghị triển khai Production & Chạy test

- **Chiến lược tải 2 bước cho giao diện người dùng**: gọi `providers="http"` (~1–2s) hiển thị kết quả ngay cho người dùng, rồi gọi nền `providers="browser"` (~10–35s) để bổ sung thêm giá đối chiếu từ Traveloka/Booking/Expedia/Hotels.com/TripAdvisor.
- **Proxy**: khi deploy lên server cloud (AWS/GCP/VPS), đặt `HOTEL_API_PROXY` bằng residential/ISP proxy để tránh IP datacenter bị rate-limit/DataDome.
- **Cache**: `TTLCache` lưu trong RAM mỗi process; nếu chạy nhiều worker Gunicorn/Uvicorn, nên bọc thêm tầng cache Redis ở lớp API.

```bash
# Chạy toàn bộ unit test offline (nhanh < 1 giây, không cần mạng / không mở trình duyệt)
.venv\Scripts\python.exe -m pytest -m "not live"

# Chạy bao gồm cả live integration test
.venv\Scripts\python.exe -m pytest
```
