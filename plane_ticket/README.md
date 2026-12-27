# plane-ticket

Thư viện Python tìm kiếm và đối chiếu giá vé máy bay **tại Việt Nam và toàn thế giới** — **không dùng Playwright**, **không cần tài khoản cá nhân hay API key**.

Hỗ trợ 3 nguồn dữ liệu:
- **Google Flights** (`provider="google"`): hỗ trợ giá `VND` gốc, chi tiết giờ bay, thời lượng, số điểm dừng, link đặt vé trực tiếp.
- **Kiwi.com GraphQL** (`provider="kiwi"`): OTA độc lập toàn cầu, không bị challenge bot, trả về link đặt vé trực tiếp `https://www.kiwi.com/en/booking/...`.
- **Vietnam Airlines Official Fare Matrix** (`provider="vna"` / `search_vna_fare_matrix`): API công khai từ trang chủ Vietnam Airlines, trả về lưới giá khứ hồi chính thức theo cặp ngày đi/về.

Chế độ mặc định `provider="auto"` ưu tiên Google Flights cho `VND` và tự động fallback sang Kiwi.com nếu Google trả challenge tạm thời.

## Cài đặt

```bash
# Cài từ file wheel cục bộ
pip install dist/plane_ticket-0.1.0-py3-none-any.whl

# Hoặc cài editable để phát triển
pip install -e ".[dev]"

# Sau khi push lên PyPI
pip install plane-ticket
```

## Sử dụng trong Python

### 1. Tìm chuyến bay (một chiều & khứ hồi)

```python
from plane_ticket import search_flights

# Nội địa Việt Nam
res = search_flights("HAN", "DAD", "2026-12-28", currency="VND")
for f in res.flights[:5]:
    print(f.airlines, f.departure_date, f.departure_time, "->", f.arrival_time, f.duration_text, f.price, f.currency)
    print("Book:", f.booking_link)

# Quốc tế (khứ hồi)
rt = search_flights(
    "SGN",
    "NRT",
    "2027-02-10",
    return_date="2027-02-17",
    currency="USD",
    provider="kiwi",
)
```

### 2. Đối chiếu chéo Google Flights + Kiwi.com

```python
from plane_ticket import compare_flights

report = compare_flights(
    "HAN",
    "DAD",
    "2026-12-28",
    airline_filter="Vietnam Airlines",
)
for row in report.rows:
    print(row.flight_numbers, row.departure_time, "->", row.arrival_time, row.prices)
```

### 3. Tra lưới giá khứ hồi chính thức từ Vietnam Airlines

```python
from plane_ticket import search_vna_fare_matrix

matrix = search_vna_fare_matrix("HAN", "DAD", "2026-12-28", "2026-12-30")
if matrix.exact_match:
    print(matrix.exact_match.price, matrix.exact_match.currency, matrix.exact_match.booking_link)
```

## Sử dụng qua CLI

```bash
# Tìm vé một chiều
plane-ticket SGN HAN 2027-01-15 --currency VND --limit 5

# Lọc theo hãng & đối chiếu chéo
plane-ticket HAN DAD 2026-12-28 --airline "Vietnam Airlines" --compare

# Lưới giá khứ hồi chính thức từ Vietnam Airlines
plane-ticket HAN DAD 2026-12-28 --return-date 2026-12-30 --provider vna

# Xuất JSON
plane-ticket JFK LHR 2027-02-10 --currency USD --json
```

## Phát triển, kiểm thử & build PyPI

```bash
# Chạy toàn bộ test (unit + live)
pytest -v

# Build wheel & sdist
python -m build

# Kiểm tra metadata gói trước khi upload PyPI
twine check dist/*

# Upload lên PyPI (khi đã cấu hình token)
twine upload dist/*
```

## License

MIT
