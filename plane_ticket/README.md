# plane-ticket

Thư viện Python tìm kiếm, lọc và đối chiếu giá vé máy bay **tại Việt Nam và toàn thế giới** — **không dùng Playwright**, **không cần tài khoản cá nhân hay API key**.

## Tính năng nổi bật

- **Google Flights là nguồn chính** (`provider="auto"` luôn ưu tiên Google Flights cho mọi loại tiền tệ `VND`, `USD`, `GBP`, `EUR`..., tự động fallback sang **Kiwi.com GraphQL** khi Google gặp challenge tạm thời).
- **Nguồn phụ & đối chiếu**:
  - **Kiwi.com GraphQL** (`provider="kiwi"`): OTA toàn cầu, hỗ trợ cả chặng đi (`segments`) và chặng về (`return_segments`) cho vé khứ hồi, kèm link đặt vé trực tiếp.
  - **Vietnam Airlines Official Fare Matrix** (`provider="vna"` / `search_vna_fare_matrix`): API công khai từ trang chủ Vietnam Airlines trả về lưới giá khứ hồi chính thức theo cặp ngày đi/về.
  - **Đối chiếu chéo** (`compare_flights` / `--compare`): so khớp trực tiếp cùng số hiệu chuyến bay giữa Google Flights & Kiwi.com.
- **Toàn cầu + nhận diện tên thành phố**: hỗ trợ mọi mã sân bay IATA 3 chữ cái và tra cứu theo tên tiếng Việt/Anh (`"Hà Nội"`, `"TP.HCM"`, `"Đà Nẵng"`, `"Phú Quốc"`, `"Tokyo"`, `"London"`...).
- **Lọc & sắp xếp đầy đủ**: lọc theo hãng (`airline`), khung giờ cất/hạ cánh (`departure_after`, `departure_before`, `arrival_after`, `arrival_before`), giá tối đa (`max_price`), số điểm dừng (`nonstop`, `max_stops`), và sắp xếp (`price`, `duration`, `departure`).
- **Quét lịch giá & tìm ngày tốt nhất**: `search_date_range()` và `find_best_dates()` (CLI `--scan-days` + `--best-dates`).
- **Hành khách & đoàn đông (> 9 người)**: hỗ trợ `adults`, `children`, `infants`; tự động chia batch `<= 9` người/PNR (ví dụ 20 người → `[9, 9, 2]`), xác minh `>= 9` ghế trống và ước tính tổng tiền cả đoàn + `price_per_person`.
- **Chi tiết hành trình & Exception rõ ràng**: tự động tính thời gian quá cảnh (`layovers`), hỗ trợ `async` (`async_search_flights`), hệ thống exception riêng (`PlaneTicketError`, `ValidationError`, `ProviderHTTPError`, `ProviderBlockedError`).

## Cài đặt

```bash
# Cài từ file wheel cục bộ (đưa vào project khác)
pip install dist/plane_ticket-0.5.0-py3-none-any.whl

# Hoặc cài editable để phát triển
pip install -e ".[dev]"

# Sau khi push lên PyPI
pip install plane-ticket
```

## Sử dụng trong Python

### 1. Tìm chuyến bay (lọc hãng, khung giờ, giá, hành khách)

```python
from plane_ticket import search_flights

# Hỗ trợ nhập mã IATA hoặc tên thành phố
res = search_flights(
    "Hà Nội",
    "Đà Nẵng",
    "2027-01-15",
    currency="VND",
    adults=2,
    children=1,
    airline="vna",                # hoặc "Vietnam Airlines", "vietjet", "bamboo", "VJ", "QH"
    departure_after="07:00",
    departure_before="15:00",
    arrival_before="17:00",
    max_stops=0,
    max_price=8_000_000,
    sort_by="price",              # "price" | "duration" | "departure"
)
for f in res.flights[:5]:
    print(f.airlines, f.departure_date, f.departure_time, "->", f.arrival_time)
    print("Duration:", f.duration_text, "| Layovers:", f.layovers)
    print("Total:", f.price, f.currency, "| Per pax:", f.price_per_person)
    print("Book:", f.booking_link)
```

### 2. Tìm vé cho đoàn đông (ví dụ 20 người)

Các hệ thống đặt vé online (Google Flights, Kiwi, GDS) giới hạn tối đa **9 hành khách / lượt đặt (PNR)**. Khi tổng số khách `> 9`, thư viện tự động chia batch hợp lệ (`[9, 9, 2]`), kiểm tra chuyến còn `>= 9` ghế và ước tính tổng giá cả đoàn:

```python
from plane_ticket import search_flights

group = search_flights("SGN", "HAN", "2027-01-20", adults=20, currency="VND", sort_by="price")
if group.group_info:
    print(group.group_info.note)
    print("Batches:", [b.total for b in group.group_info.batches])  # [9, 9, 2]
    print("Seats confirmed:", group.group_info.seats_confirmed)      # False (max verified: 9)

for f in group.flights[:3]:
    print(f.airlines, f.price, f.currency, f"(~{f.price_per_person:,}/pax)")
```

### 3. Quét nhiều ngày & tìm danh sách ngày/giờ tốt nhất

```python
from plane_ticket import find_best_dates, search_date_range

# Top 3 ngày rẻ & đẹp nhất trong 7 ngày liên tiếp
best = find_best_dates(
    "Hà Nội",
    "Đà Nẵng",
    "2027-01-15",
    days=7,
    top_n=3,
    airline="vna",
    departure_after="07:00",
    departure_before="15:00",
)
for item in best:
    print(item.departure_date, item.cheapest_price, item.currency, item.cheapest_flight.departure_time)

# Hoặc lấy đủ từng ngày theo thứ tự thời gian
calendar = search_date_range("SGN", "NRT", "2027-02-10", days=5, trip_length_days=7, currency="USD")
```

### 4. Đối chiếu chéo, Vietnam Airlines chính thức, Async & Tra cứu sân bay

```python
import asyncio
from plane_ticket import (
    ProviderBlockedError,
    ProviderHTTPError,
    ValidationError,
    async_search_flights,
    compare_flights,
    resolve_airport,
    search_airports,
    search_vna_fare_matrix,
)

# Tra cứu sân bay
print(resolve_airport("Phú Quốc"))      # "PQC"
print([a.code for a in search_airports("vietnam")][:5])

# Đối chiếu chéo Google Flights + Kiwi.com
report = compare_flights("HAN", "DAD", "2027-01-15", airline_filter="vna")
for row in report.rows:
    print(row.flight_numbers, row.departure_time, "->", row.arrival_time, row.prices)

# Lưới giá khứ hồi chính thức từ Vietnam Airlines
matrix = search_vna_fare_matrix("HAN", "DAD", "2027-01-15", "2027-01-18")
if matrix.exact_match:
    print(matrix.exact_match.price, matrix.exact_match.currency, matrix.exact_match.booking_link)

# Dùng trong FastAPI / bot asyncio + bắt lỗi cụ thể
async def main():
    try:
        res = await async_search_flights("JFK", "LHR", "2027-02-10", currency="USD", retries=2)
        print(len(res.flights))
    except ValidationError as e:
        print("Sai tham số:", e)
    except (ProviderBlockedError, ProviderHTTPError) as e:
        print("Lỗi tạm thời từ nguồn dữ liệu:", e)

asyncio.run(main())
```

## Sử dụng qua CLI

```bash
# Tìm vé một chiều + sắp xếp theo giá + lọc hành khách
plane-ticket SGN HAN 2027-01-15 --adults 2 --children 1 --sort price --limit 5

# Tìm vé cho đoàn 20 người
plane-ticket SGN HAN 2027-01-20 --adults 20 --sort price --limit 5

# Nhập tên thành phố, lọc hãng + khung giờ & xếp hạng ngày tốt nhất
plane-ticket "Hà Nội" "Đà Nẵng" 2027-01-15 --airline vna --departure-after 07:00 --departure-before 15:00 --scan-days 5 --best-dates

# Đối chiếu chéo Google Flights + Kiwi.com (+ VNA chính thức nếu có --return-date)
plane-ticket HAN DAD 2027-01-15 --return-date 2027-01-18 --airline vna --compare

# Tra lưới giá khứ hồi chính thức từ Vietnam Airlines
plane-ticket HAN DAD 2027-01-15 --return-date 2027-01-18 --provider vna

# Xuất JSON
plane-ticket JFK LHR 2027-02-10 --currency USD --json
```

### Bảng tham số CLI

| Tham số | Mô tả |
|---|---|
| `origin`, `destination`, `departure_date` | Điểm đi, điểm đến (mã IATA hoặc tên thành phố), ngày đi `YYYY-MM-DD` |
| `--return-date YYYY-MM-DD` | Ngày về (tìm vé khứ hồi) |
| `--currency CODE` | Đơn vị tiền tệ (`VND`, `USD`, `JPY`, `GBP`, `EUR`, `THB`...) hoặc `auto` tự nhận theo quốc gia điểm đi (mặc định `auto`) |
| `--adults`, `--children`, `--infants` | Số người lớn, trẻ em (2–11t), em bé (`<2t`) |
| `--cabin` | `economy`, `premium economy`, `business`, `first` |
| `--airline QUERY` | Lọc theo tên hãng, alias hoặc mã IATA (`vna`, `vietjet`, `bamboo`, `VN`, `VJ`, `QH`...) |
| `--nonstop` / `--max-stops N` | Chỉ bay thẳng hoặc giới hạn số điểm dừng |
| `--max-price AMOUNT` | Lọc tổng giá tối đa |
| `--departure-after`, `--departure-before` | Lọc khung giờ cất cánh (`HH:MM`) |
| `--arrival-after`, `--arrival-before` | Lọc khung giờ hạ cánh (`HH:MM`) |
| `--sort` | Sắp xếp theo `price`, `duration`, hoặc `departure` |
| `--scan-days N` + `--best-dates` | Quét N ngày liên tiếp; thêm `--best-dates` để xếp hạng ngày rẻ/tốt nhất trước |
| `--compare` | Đối chiếu chéo Google Flights & Kiwi.com |
| `--provider` | `auto` (mặc định), `google`, `kiwi`, hoặc `vna` |
| `--limit N` / `--json` | Giới hạn số kết quả hiển thị / xuất JSON |

## Phát triển, kiểm thử & build PyPI

```bash
# Chạy unit test nhanh (offline, không gọi mạng)
pytest -m "not live" -v

# Chạy live integration test (gọi mạng thật)
pytest -m live -v

# Chạy toàn bộ test
pytest -v

# Build wheel & sdist
python -m build

# Kiểm tra metadata gói trước khi upload PyPI
twine check dist/*

# Upload lên PyPI (khi đã cập nhật authors/urls trong pyproject.toml & cấu hình token)
twine upload dist/*
```

## License

MIT
