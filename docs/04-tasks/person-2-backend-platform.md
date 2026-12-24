# 👤 Person 2 — Hà Đăng Huy & Phạm Đình Ánh Dương (Backend Platform & Services)

> **Người phụ trách**: 
> - **Hà Đăng Huy** (Backend Dev B: External Travel APIs, PyBreaker Circuit Breaker, Upstash Redis L2 Cache)
> - **Phạm Đình Ánh Dương** (Backend Dev C: Supabase Auth & JWT, Link Invitations, Notification Services, PDF & Calendar (.ics) Export, Input Filter & Multi-Stage Plan History)  
> **Tham gia bắt buộc**: Contract Session (Sprint 0), Integration Day cuối mỗi Sprint.  
> **Quy định tracking bắt buộc**: Sau khi hoàn thành code và test mỗi task, đổi `[ ]` thành `[x]` kèm link PR, ngày hoàn thành và cập nhật tài liệu kỹ thuật tương ứng theo [post-task-documentation.md](../01-workflow/post-task-documentation.md).

---

## 📊 Progress Tracker

| Sprint | Số Tasks | Phụ trách | Đã hoàn thành | Trạng thái |
|:---:|:---:|:---:|:---:|:---:|
| **Sprint 0** | 1 Task | Phạm Đình Ánh Dương | 1/1 | ✅ Done (TASK-002) |
| **Sprint 1** | 7 Tasks | Hà Đăng Huy (2) + Phạm Đình Ánh Dương (5) | 7/7 | ✅ Done |
| **Sprint 2** | 5 Tasks | Hà Đăng Huy (4) + Phạm Đình Ánh Dương (1) | 5/5 | ✅ Done |
| **Sprint 3** | 3 Tasks | Phạm Đình Ánh Dương | 3/3 | ✅ Done |
| **Sprint 4** | 2 Tasks | Phạm Đình Ánh Dương | 2/2 | ✅ Done |
| **Tổng cộng** | **20 Tasks** | 2 Thành viên | 20/20 | ✅ Done |

---

## 🛠️ Detailed Sprint Backlog

### Sprint 0 — Contract Session (Phụ trách: Phạm Đình Ánh Dương)
- [X] **`TASK-002`** `[BE-Services - Phạm Đình Ánh Dương]` **FastAPI APIRouter Skeleton & Swagger Docs**
  - **Feature**: N/A (Contract)
  - **Target Files**: `backend/app/api/v1/` (`auth.py`, `events.py`, `chat.py`, `plans.py`, `votes.py`, `places.py`, `export.py`, `admin.py`)
  - **Acceptance Criteria**: Routes trả về `501 Not Implemented` khớp Pydantic DTOs, Swagger xem được tại `http://localhost:8000/docs`.

### Sprint 1 — Auth APIs, Upstash Redis Cache & PyBreaker Base
- [x] **`TASK-107`** `[BE-Platform - Hà Đăng Huy]` **HTTPX Async Client & Upstash Redis L2 Caching Service** *(Branch: `feature/TASK-107-108-redis-cache-places-api`)*
  - **Feature**: #27, #28
  - **Target Files**: `backend/app/core/redis.py`, `backend/app/services/cache_service.py`
  - **Acceptance Criteria**: Decorator `@cache_response(ttl=86400)` lưu và đọc kết quả POIs từ Upstash Redis qua kết nối TLS (`rediss://`).
  - **Docs & Tracking**: Cập nhật `tech-stack.md` + tick `[x]`.
- [x] **`TASK-108`** `[BE-Platform - Hà Đăng Huy]` **Google Places API Base Service & PyBreaker Wrapper** *(Branch: `feature/TASK-107-108-redis-cache-places-api`, cập nhật `GG_Place` trên `feature/n5-gmaps-reverse-api-integration`)*
  - **Feature**: #24, #27
  - **Target Files**: `backend/app/services/places_service.py`, `backend/app/services/gmaps_adapter.py`
  - **Acceptance Criteria**: Truy vấn Google Places API New bằng `httpx.AsyncClient` bọc trong `PyBreaker` (timeout 2.5s, tự động ngắt mạch khi lỗi). Đã tích hợp `GGMapsWebAdapter` (`GG_Place` reverse-API keyless fallback qua `asyncio.to_thread` + cache index `gmaps_poi:{place_id}`) và `POIItem.to_llm_compact_dict()` nén ~85% token cho AI Agent (Mục 3.2).
  - **Docs & Tracking**: Cập nhật `api-design-guide.md` + tick `[x]`.
- [X] **`TASK-102`** `[BE-Services - Phạm Đình Ánh Dương]` **User Registration & Password Hashing**
  - **Feature**: #2
  - **Target Files**: `backend/app/api/v1/auth.py`, `backend/app/services/auth_service.py`
  - **Acceptance Criteria**: `POST /auth/register` hash mật khẩu bằng `bcrypt` (cost $\ge 10$), lưu user vào Supabase, trả về JWT tokens.
  - **Docs & Tracking**: Cập nhật `api-design-guide.md` + tick `[x]`.
- [X] **`TASK-103`** `[BE-Services - Phạm Đình Ánh Dương]` **Google & Facebook OAuth2 Integration**
  - **Feature**: #1
  - **Target Files**: `backend/app/api/v1/auth.py`, `backend/app/core/oauth.py`
  - **Acceptance Criteria**: `POST /auth/login/google` đổi auth code lấy token, lưu user vào database Supabase.
  - **Docs & Tracking**: Cập nhật `api-design-guide.md` + tick `[x]`.
- [X] **`TASK-104`** `[BE-Services - Phạm Đình Ánh Dương]` **JWT Access & Refresh Token Rotation**
  - **Feature**: #4
  - **Target Files**: `backend/app/core/security.py`, `backend/app/api/v1/auth.py`
  - **Acceptance Criteria**: Access token 15 phút, Refresh token 7 ngày trong httpOnly cookie.
  - **Docs & Tracking**: Cập nhật `api-design-guide.md` + tick `[x]`.
- [X] **`TASK-105`** `[BE-Services - Phạm Đình Ánh Dương]` **Forgot & Reset Password Flow**
  - **Feature**: #3
  - **Target Files**: `backend/app/api/v1/auth.py`, `backend/app/services/email_service.py`
  - **Acceptance Criteria**: `POST /auth/forgot-password` gửi email token 1 lần (TTL 15 phút) qua SMTP.
  - **Docs & Tracking**: Cập nhật `api-design-guide.md` + tick `[x]`.
- [X] **`TASK-106`** `[BE-Services - Phạm Đình Ánh Dương]` **User Profile API (GET & PATCH)**
  - **Feature**: #5
  - **Target Files**: `backend/app/api/v1/users.py`, `backend/app/services/user_service.py`
  - **Acceptance Criteria**: `GET /users/me` và `PATCH /users/me` cập nhật họ tên, avatar URL.
  - **Docs & Tracking**: Cập nhật `api-design-guide.md` + tick `[x]`.

### Sprint 2 — External Travel APIs & Link Invitations
- [x] **`TASK-205`** `[BE-Platform - Hà Đăng Huy]` **Google Places Search with Category & Hours Filter** *(Branch: `feature/TASK-205-places-category-hours-filter`, mở rộng `GG_Place` Geo/Reviews/Routes trên `feature/n5-gmaps-reverse-api-integration`)*
  - **Feature**: #24, #25
  - **Target Files**: `backend/app/api/v1/places.py`, `backend/app/services/places_service.py`, `backend/app/services/routing_and_reviews_service.py`
  - **Acceptance Criteria**: `GET /places/search?category=...` lọc địa điểm kèm cờ `open_now` và gán metadata; bổ sung `GeoMasterService` hỗ trợ `/places/autocomplete`, `/places/geocode`, `/places/reverse-geocode`, `/places/{placeId}/reviews`, `/places/routes/compute`, `/places/routes/matrix` và `estimate_transit_smart()`.
  - **Docs & Tracking**: Cập nhật `api-design-guide.md` + tick `[x]`.
- [x] **`TASK-206`** `[BE-Platform - Hà Đăng Huy]` **Lodging & Tours Integration (Agoda, Booking.com, Klook)** *(Branch: `feature/TASK-206-lodging-tours-integration`, nâng cấp live `GG_Place` trên `feature/n5-gmaps-reverse-api-integration`)*
  - **Feature**: #25
  - **Target Files**: `backend/app/services/external_travel_service.py`, `backend/app/api/v1/places.py`
  - **Acceptance Criteria**: Cung cấp link và thông tin chỗ ở, vé trải nghiệm Klook; bổ sung `GET /places/hotels/search` và làm giàu giá live (`is_live_price=True`), số sao, tiện ích thật từ `GG_Place`.
  - **Docs & Tracking**: Cập nhật `api-design-guide.md` + tick `[x]`.
- [x] **`TASK-207`** `[BE-Platform - Hà Đăng Huy]` **OpenWeatherMap Integration Service**
  - **Feature**: #26
  - **Target Files**: `backend/app/api/v1/utils.py`, `backend/app/services/weather_service.py`
  - **Acceptance Criteria**: `GET /weather?lat=&lng=` trả về thông tin nhiệt độ và cảnh báo mưa; cache 3 giờ trên Redis.
  - **Docs & Tracking**: Cập nhật `api-design-guide.md` + tick `[x]`.
- [x] **`TASK-208`** `[BE-Platform - Hà Đăng Huy]` **Currency Converter API & Redis TTL Store**
  - **Feature**: #28
  - **Target Files**: `backend/app/api/v1/utils.py`, `backend/app/services/currency_service.py`
  - **Acceptance Criteria**: `GET /exchange-rate` trả về tỷ giá hối đoái cho các chuyến đi ASEAN; cache 12 giờ.
  - **Docs & Tracking**: Cập nhật `api-design-guide.md` + tick `[x]`.
- [x] **`TASK-203`** `[BE-Services - Phạm Đình Ánh Dương]` **Invite via Link & Role Assignment APIs**
  - **Feature**: #8
  - **Target Files**: `backend/app/models/invitation.py`, `backend/app/api/v1/invitations.py`
  - **Acceptance Criteria**: `POST /events/{id}/invitations` tạo token mời tức thì, người nhận join vào `event_members`.
  - **Docs & Tracking**: Cập nhật `api-design-guide.md` + tick `[x]`.

### Sprint 3 — Notifications, PDF & Calendar Export (Phụ trách: Phạm Đình Ánh Dương)
- [x] **`TASK-311`** `[BE-Services - Phạm Đình Ánh Dương]` **Email Notification Service (SMTP)**
  - **Feature**: Notification
  - **Target Files**: `backend/app/services/notification_service.py`
  - **Acceptance Criteria**: Gửi email mời vào phòng, thông báo khi mở vote điểm dừng và khi kế hoạch được chốt chính thức.
  - **Docs & Tracking**: Cập nhật `api-design-guide.md` + tick `[x]`.
- [x] **`TASK-312`** `[BE-Services - Phạm Đình Ánh Dương]` **PDF Export Service (WeasyPrint)**
  - **Feature**: #36
  - **Target Files**: `backend/app/api/v1/export.py`, `backend/app/services/export_service.py`
  - **Acceptance Criteria**: `GET /events/{id}/export/pdf` xuất file PDF chuyên nghiệp chứa bản đồ, timeline và chi phí dự kiến.
  - **Docs & Tracking**: Cập nhật `api-design-guide.md` + tick `[x]`.
- [x] **`TASK-313`** `[BE-Services - Phạm Đình Ánh Dương]` **Calendar (.ics) Export Service**
  - **Feature**: #37
  - **Target Files**: `backend/app/api/v1/export.py`, `backend/app/services/calendar_service.py`
  - **Acceptance Criteria**: `GET /events/{id}/export/calendar` tạo file `.ics` đồng bộ vào Google Calendar / Apple Calendar.
  - **Docs & Tracking**: Cập nhật `api-design-guide.md` + tick `[x]`.

### Sprint 4 — Input Filter & Multi-Stage Plan History (Phụ trách: Phạm Đình Ánh Dương)
- [x] **`TASK-404`** `[BE-Services - Phạm Đình Ánh Dương]` **Bộ Lọc Đầu Vào Cốt Lõi (Gateway Input Filter & Core Parameter Validation)** *(Branch: `feature/TASK-404-gateway-input-filter`)*
  - **Feature**: #38
  - **Target Files**: `backend/app/middleware/input_filter.py`, `backend/app/services/filter_service.py`, `backend/app/api/v1/chat.py`
  - **Acceptance Criteria**: Lọc bỏ tin nhắn rác/chém gió không kích hoạt AI (`PASS_CHAT_ONLY`); kiểm tra bắt buộc phải có Location (Điểm đến) và Date (Thời gian/Ngày đi) trước khi đẩy task vào Redis Streams (`ai:tasks`); phản hồi hướng dẫn người dùng nếu thiếu tham số cốt lõi (`NEEDS_CLARIFICATION`).
  - **Docs & Tracking**: Cập nhật `docs/03-architecture/ai-agent-architecture.md`, `docs/02-standards/api-design-guide.md` + tick `[x]`.
- [x] **`TASK-415`** `[BE-Services - Phạm Đình Ánh Dương]` **Dịch Vụ Lịch Sử Phiên Bản Plan 4 Giai Đoạn (Multi-Stage Plan History Service)** *(Branch: `feature/TASK-415-plan-history-service`)*
  - **Feature**: #39
  - **Target Files**: `backend/app/services/plan_history_service.py`, `backend/app/api/v1/plans.py`
  - **Acceptance Criteria**: `GET /events/{id}/plans`, `GET /events/{id}/plans/{planId}` và `GET /events/{id}/plans/{planId}/history`; truy xuất chuỗi `version_chain` (`v1 -> v2 -> v3`) và dữ liệu các mốc (Initial do AI gợi ý `is_initial_stop = TRUE`, Finalized đã chốt `is_finalized_stop = TRUE`, Ongoing thích ứng thực tế qua `replaced_by_stop_id` và `stop_status`, Rejected/Skipped); tuyệt đối không ghi đè mất dấu.
  - **Docs & Tracking**: Cập nhật `docs/03-architecture/database-schema.md`, `docs/02-standards/api-design-guide.md` + tick `[x]`.

### Đồng Bộ Tính Năng Từ `fe_demo`
- [x] **`TASK-216`** **Friends Network & Join Requests API (`friendships`, `event_join_requests`)** *(Branch: `feature/TASK-216-416-friends-join-memories` - 21/12/2026)*
  - **Feature**: #43
  - **Target Files**: `backend/app/models/friendship.py`, `backend/app/api/v1/friends.py`, `backend/app/api/v1/events.py`
  - **Acceptance Criteria**: CRUD bạn bè (`/friends`, tìm kiếm & bắt buộc xác nhận lời mời), tham gia phòng qua mã mời (`/events/join-by-code` theo 3 chế độ `FRIENDS_AUTO` | `APPROVAL_REQUIRED` | `INSTANT`), mời bạn bè vào phòng (`POST /events/{id}/invite-friend` — thành viên mời vẫn cần Host duyệt), duyệt/từ chối `event_join_requests`.
  - **Docs & Tracking**: Đã tách model/router chuẩn, thêm Alembic migration `d4e5f6a7b8c9`, kiểm tra trùng lời mời 2 chiều & phân quyền `addressee_id`, hỗ trợ `invite_policy` (đã tắt `guest_preview`), cập nhật `api-design-guide.md`.
- [x] **`TASK-416`** **Trip Memories & Search API (`trip_memories`, `memory_comments`)** *(Branch: `feature/TASK-216-416-friends-join-memories` - 21/12/2026)*
  - **Feature**: #46
  - **Target Files**: `backend/app/models/memory.py`, `backend/app/api/v1/memories.py`
  - **Acceptance Criteria**: Đăng bài kỷ niệm, đánh giá sao, thích/bình luận và tìm kiếm theo từ khóa/chuyến đi/địa điểm (`/memories?q=&trip_id=&location=`).
  - **Docs & Tracking**: Đã chuẩn hóa bảng `memory_comments` (hỗ trợ `parent_comment_id`), validate `rating` 1..5, CRUD sửa/xóa bài & bình luận, kiểm tra quyền thành viên phòng (bắt buộc là thành viên, đã bỏ `allow_guest_preview`), cập nhật `api-design-guide.md`.
