# hotel-api

Thư viện Python gọn nhẹ, dạng module, **không dùng Playwright trong thành phẩm** và **không cần tài khoản cá nhân**, giúp tìm khách sạn, kiểm tra giá, kiểm tra phòng còn trống (chi tiết từng loại phòng), lấy link đặt phòng, số điện thoại liên hệ và **nhận xét thật từ người dùng**.

## Tính năng chính

- **Tìm khách sạn toàn cầu** qua **Google Hotels** (nguồn chính), **Agoda**, **Airbnb**, **Trip.com**
- **Check còn phòng & danh sách từng loại phòng**: số phòng còn lại, giá/đêm, tổng giá, ăn sáng, miễn phí hủy (qua **Agoda**)
- **Số điện thoại liên hệ (`tel:`) & website chính thức** (qua **Google Hotels**)
- **Link đặt phòng đối chiếu** sang **Booking.com, Agoda, Trip.com, Traveloka, Hotels.com, Expedia** (qua **Google Hotels**)
- **Nhận xét thật (nội dung chữ tiếng Việt/Anh)**: tác giả, link Google Maps, ngày đăng, điểm số, loại phòng từ **Google Maps, Tripadvisor, và Agoda**
- **Không phụ thuộc trình duyệt** (chỉ dùng `curl_cffi` + `pydantic`)

## Cài đặt

### Dùng trong dự án khác (editable hoặc từ wheel)

```bash
pip install -e D:\LT\hotel_api
```

Hoặc copy trực tiếp thư mục `hotel_api/` (bao gồm `hotel_api/providers/agoda_query_template.json`) vào dự án và cài 2 dependency:

```bash
pip install curl_cffi pydantic
```

## Sử dụng nhanh

### 1. Tìm khách sạn theo số lượng chỉ định, bộ lọc & sắp xếp (mặc định: Google Hotels → Agoda → Airbnb → Trip.com)

```python
from hotel_api import HotelClient, SearchFilter, SearchQuery

with HotelClient() as client:
    query = SearchQuery(
        destination="Da Nang",
        check_in="2027-01-15",
        check_out="2027-01-17",
        adults=2,
        rooms=1,
        limit=100,       # Đặt số lượng bất kỳ (hoặc fetch_all=True / limit=None để lấy hết không giới hạn)
        max_pages=None,  # None = tự động phân trang cho đến khi hết kết quả
        sort_by="price_asc",  # price_asc, price_desc, rating_desc, reviews_desc, stars_desc
        filters=SearchFilter(
            min_price=400_000,
            max_price=2_500_000,
            min_stars=3.0,
            min_rating=8.0,          # Chuẩn thang /10 (tự quy đổi cả nguồn /5)
            min_reviews=50,
            available_only=True,
            keyword="Mỹ Khê",
            exclude_keywords=["Hostel"],
            center_lat=16.0544,      # Lọc bán kính theo tọa độ
            center_lon=108.2470,
            max_distance_km=5.0,
            custom_filter=lambda h: "beach" in h.name.lower() or (h.available_rooms or 0) >= 2,
        ),
    )
    hotels = client.search(query)
    for h in hotels:
        print(f"[{h.provider}] {h.name} | {h.price_per_night} {h.currency}/đêm | còn={h.is_available} | {h.booking_url}")
```

Cũng có thể truyền nhanh `custom_filter` trực tiếp vào `client.search(query, custom_filter=lambda h: ...)` hoặc lọc phòng với `RoomFilter(breakfast_only=True, refundable_only=True, max_price=..., custom_filter=...)` trong `client.get_rooms(...)`.

### 2. Tra cứu trọn gói 1 khách sạn (all-in-one)

Gộp đủ: **danh sách phòng còn trống + số phòng còn lại + giá + SĐT + website + link đặt OTA + nhận xét thật Google Maps / Tripadvisor / Agoda**.

```python
from hotel_api import HotelClient

with HotelClient() as client:
    detail = client.inspect_hotel(
        "33985059",  # hotel_id từ kết quả search Agoda
        destination="Da Nang",
        check_in="2027-01-15",
        check_out="2027-01-17",
        adults=2,
        rooms=1,
    )
    print(detail.name, detail.phone, detail.website)
    print("Link OTA:", [(o.partner, o.url) for o in detail.booking_offers])
    for room in detail.rooms:
        print(f"- {room.name} | còn {room.available_rooms} phòng | {room.price_per_night} {room.currency}/đêm")
    if detail.reviews:
        for rv in detail.reviews.items[:5]:
            print(f"[{rv.source}] {rv.author} ({rv.date}) {rv.rating}/{rv.scale}: {rv.text}")
```

### 3. Lấy SĐT, link đặt OTA & review thật theo tên khách sạn

```python
from hotel_api import HotelClient

with HotelClient() as client:
    info = client.find_contact("Peninsula Hotel Danang", destination="Da Nang")
    if info:
        print(info.phone, info.website)
        print([o.partner for o in info.booking_offers])
        for rv in info.reviews.items[:3]:
            print(f"[{rv.source}] {rv.author}: {rv.text}")
```

### 4. Chỉ lấy nhận xét thật

```python
with HotelClient() as client:
    agoda_reviews = client.get_reviews("agoda", "33985059", limit=10)
    gmaps_reviews = client.get_reviews("google_hotels", "<google_entity_id>", limit=10)
```

### 5. Tích hợp vào Backend Web (FastAPI / Async + TTL Cache + Diagnostics)

- `HttpClient` dùng **session riêng cho mỗi luồng (`threading.local()`)**, tự động retry lỗi tạm thời (`429/502/503/504`).
- Tích hợp sẵn **`TTLCache`** (`cache_ttl=300.0` mặc định 5 phút, `max_size=512`).
- **`AsyncHotelClient`** chạy không block event loop; **`search_with_status()`** trả kèm trạng thái từng nguồn (`ok`, `cached`, `elapsed_ms`, `error`).

```python
from fastapi import FastAPI
from hotel_api import AsyncHotelClient, SearchQuery

app = FastAPI()
hotel_client = AsyncHotelClient(cache_ttl=300.0, proxy=None)  # có thể truyền proxy="http://..." trên server cloud

@app.get("/api/hotels/search")
async def search_hotels(destination: str, check_in: str, check_out: str):
    q = SearchQuery(destination=destination, check_in=check_in, check_out=check_out, limit=20)
    resp = await hotel_client.search_with_status(q)
    return resp.model_dump()
```

## Phạm vi hỗ trợ các nền tảng

| Nguồn | Vai trò | Phạm vi |
|---|---|---|
| `google_hotels` | Nguồn chính (tên KS, SĐT, web, link Booking/Agoda/Trip/Traveloka/Hotels.com, review Google Maps + Tripadvisor) | Toàn thế giới |
| `agoda` | Search, danh sách phòng chi tiết & số phòng còn lại, giá, review xác minh | Toàn thế giới |
| `airbnb` | Search căn hộ/homestay, giá, rating, link đặt | Toàn thế giới |
| `trip_com` | Search đối chiếu giá, trạng thái còn phòng | 11 thành phố sẵn (Đà Nẵng, Hà Nội, TP.HCM, Hội An, Nha Trang, Phú Quốc, Đà Lạt, Huế, Bangkok, Singapore, Tokyo) hoặc truyền `cityId` số |
| `booking` *(tùy chọn)* | Search **Booking.com** trực tiếp qua Playwright headless chuẩn (`pip install -e ".[booking]"`, gọi `providers=["booking"]`) | Toàn thế giới |

> **Ghi chú:** Các trang chặn bot cứng (`Traveloka`, `TripAdvisor`, `Klook`, `Hotels.com`, `Vrbo`) không được bypass trực tiếp. `hotel-api` lấy link đặt phòng đối chiếu (và review Tripadvisor) thông qua **Google Hotels**.

## Cấu trúc dự án

```text
hotel_api/
├── __init__.py
├── client.py              # HotelClient (search, get_detail, get_reviews, find_contact, inspect_hotel)
├── http_client.py         # Wrapper curl_cffi (không Playwright)
├── models.py              # Pydantic v2 schemas
└── providers/
    ├── base.py
    ├── google_hotels.py   # Nguồn chính + review RPC (ocp93e)
    ├── agoda.py           # Autocomplete + GraphQL search + rooms + reviews
    ├── agoda_query_template.json
    ├── airbnb.py          # SSR StaysSearch + StaysPdpSections
    └── trip_com.py        # SSR hotelList
tests/
├── test_models.py         # Unit tests + AST test đảm bảo không import playwright
├── test_providers_unit.py # Offline parser unit tests
└── test_live.py           # Live integration tests
```

## Chạy test

```bash
# Tạo môi trường ảo (nếu chưa có)
python -m venv .venv
.venv\Scripts\python.exe -m pip install -e ".[dev]"

# Chạy chỉ unit test (offline, nhanh)
.venv\Scripts\python.exe -m pytest -m "not live"

# Chạy toàn bộ unit + live test
.venv\Scripts\python.exe -m pytest
```
