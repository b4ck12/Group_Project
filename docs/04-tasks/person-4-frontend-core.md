# 👤 Person 4 — Hà Đăng Huy (Frontend Dev A: Core Flows UI)

> **Người phụ trách**: **Hà Đăng Huy**  
> **Sở hữu**: Giao diện người dùng cho Auth, Room Dashboard, Bộ chọn phạm vi (Day Hangouts vs Vacations), Dòng thời gian tương tác (Interactive Timeline), Nút bấm khóa đồng thuận (Consensus Header: Macro Lock & Final Lock), và Canvas Bản đồ Mapbox GL. Code song song với Backend Dev A qua MSW (Mock Service Worker), ghép nối API thật ở Integration Day.  
> **Quy định tracking bắt buộc**: Sau khi hoàn thành code và test mỗi task, đổi `[ ]` thành `[x]` kèm link PR, ngày hoàn thành và cập nhật tài liệu kỹ thuật tương ứng theo [post-task-documentation.md](../01-workflow/post-task-documentation.md).
> **Đồng bộ UI/UX với `design/fe_demo`**: Giao diện thống nhất 3 tầng nền Warm Sand (`#f4efe6`) / Pure White (`#ffffff`) / Warm Linen (`#faf7f2`) / Deep Navy (`#12305c`) + font `Be Vietnam Pro`, bỏ màn hình chuẩn bị riêng (chuyển **Phụ lục · Chuẩn bị chuyến đi** vào biểu mẫu thu gọn trong Chat), phân tách **Phần 1 · Hướng đi tổng thể** và **Phần 2 · Chủ đề từng ngày**, tương tác **Thích** + **Góp ý cho `@TripMate`** (không Dislike), ảnh nguyên tỉ lệ kèm link **Google Maps**, tùy chọn **Mở chi tiết / Thu gọn** (`showAllPlanDetails`), bản đồ dùng icon tiêu đề & bỏ chú thích dưới đáy, và thanh chuyển **3 tab cố định ở đáy màn hình mobile**.

---

## 📊 Progress Tracker

| Sprint | Số Tasks | Đã hoàn thành | Trạng thái |
|:---:|:---:|:---:|:---:|
| **Sprint 0** | 1 Task | 1/1 | ✅ Hoàn thành |
| **Sprint 1** | 3 Tasks | 3/3 | ✅ Hoàn thành |
| **Sprint 2** | 4 Tasks | 4/4 | ✅ Hoàn thành |
| **Sprint 3** | 2 Tasks | 2/2 | ✅ Hoàn thành |
| **Sprint 4** | 0 Tasks (Testing, Map Polish & Mobile) | 0/0 | ✅ Hoàn thành |
| **Tổng cộng** | **10 Tasks** | 10/10 | ✅ Hoàn thành 100% |

---

## 🛠️ Detailed Sprint Backlog

### Sprint 0 — MSW Mock Setup Cho Core APIs
- [x] **`TASK-004`** **MSW Mock Handlers Setup Cho Core APIs** *(@HaDangHuy - Sprint 0 + Synced `friends.ts`, `memories.ts`, `checklist.ts`)*
  - **Mục tiêu**: Dựng Mock Service Worker chặn các request API core để code UI song song.
  - **Target Files**: `frontend/src/mocks/handlers/` (`auth.ts`, `events.ts`, `plans.ts`, `consensus.ts`, `chat.ts`, `places.ts`, `friends.ts`, `memories.ts`, `checklist.ts`), `frontend/src/types/place.ts`, `frontend/src/main.tsx`
  - **Acceptance Criteria**: MSW intercepts `/api/v1/auth/*`, `/api/v1/events/*`, `/api/v1/places/*`, `/api/v1/friends/*`, `/api/v1/memories/*`, `/api/v1/events/:id/checklist`, và Two-Stage Consensus/Plans endpoints, trả về mock JSON chuẩn theo OpenAPI contract.
  - **Docs & Tracking**: Cập nhật `frontend/src/mocks/` + tick `[x]`.

### Sprint 1 — Design System & Auth Screens
- [x] **`TASK-111`** **Frontend Skeleton, Tailwind Theme & Layout** *(@HaDangHuy - 18/12/2026)*
  - **Feature**: #29
  - **Target Files**: `frontend/src/`, `frontend/tailwind.config.js`, `frontend/postcss.config.js`, `frontend/index.html`
  - **Acceptance Criteria**: Vite app build sạch sẽ với Tailwind CSS, component library, responsive design và khởi tạo MSW trong `main.tsx`.
  - **Docs & Tracking**: Cập nhật `docs/06-design/design-tokens.md` + tick `[x]`.
- [x] **`TASK-112`** **Login & Register UI Screens** *(@HaDangHuy - 18/12/2026)*
  - **Feature**: #1, #2
  - **Target Files**: `frontend/src/features/auth/AuthModal.tsx`, `frontend/src/lib/apiClient.ts`
  - **Acceptance Criteria**: Giao diện đăng nhập/đăng ký phẳng tối giản (Email, Mật khẩu, Tên hiển thị, Xác nhận mật khẩu, Google OAuth via `VITE_GOOGLE_CLIENT_ID`, Quên mật khẩu), kết nối `/api/v1/auth/*` (không có tài khoản thử nghiệm mẫu).
  - **Docs & Tracking**: Cập nhật `docs/06-design/user-flows.md` + tick `[x]`.
- [x] **`TASK-113`** **Forgot Password & Profile Management UI** *(@HaDangHuy - 18/12/2026)*
  - **Feature**: #3, #5
  - **Target Files**: `frontend/src/features/auth/AuthModal.tsx`, `frontend/src/features/auth/ProfileSettingsView.tsx`
  - **Acceptance Criteria**: Đổi thông tin họ tên, chỉnh Avatar (upload/emoji preset), cài đặt `showAllPlanDetails` & `showAgentTrace`.
  - **Docs & Tracking**: Cập nhật `docs/06-design/user-flows.md` + tick `[x]`.

### Sprint 2 — Room Dashboard & Leaflet Map Canvas
- [x] **`TASK-212`** **Room Creation Modal & Dual Scope Selector** *(@HaDangHuy - 18/12/2026)*
  - **Feature**: #7
  - **Target Files**: `frontend/src/components/PlanningBar.tsx`, `frontend/src/features/event/TripsView.tsx`
  - **Acceptance Criteria**: Cho phép chọn phạm vi Day Hangout hoặc Vacation, ngày đi và ngân sách.
  - **Docs & Tracking**: Cập nhật `docs/06-design/user-flows.md` + tick `[x]`.
- [x] **`TASK-213`** **Room Dashboard & Navigation Tabs** *(@HaDangHuy - 18/12/2026)*
  - **Feature**: #10
  - **Target Files**: `frontend/src/features/event/TripsView.tsx`, `frontend/src/store/useAppStore.ts`, `frontend/src/App.tsx`
  - **Acceptance Criteria**: Hiển thị danh sách chuyến đi, đồng bộ URL route (`/`, `/trips`, `/rooms/:id`, `/memories`, `/checklist`, `/friends`, `/admin`, `/profile`, `/settings`) bằng Zustand + TanStack Query, và thanh chuyển 3 tab cố định ở đáy màn hình trên mobile (không có tab gói VIP/thanh toán).
  - **Docs & Tracking**: Cập nhật `docs/06-design/user-flows.md` + tick `[x]`.
- [x] **`TASK-214`** **Member Invitation Modal & Shareable Link UI** *(@HaDangHuy - 18/12/2026)*
  - **Feature**: #8
  - **Target Files**: `frontend/src/features/friends/InviteModal.tsx`, `frontend/src/features/friends/FriendsView.tsx`
  - **Acceptance Criteria**: Nút sao chép link mời tức thì, hiển thị danh sách thành viên hiện tại trong phòng và duyệt yêu cầu tham gia.
  - **Docs & Tracking**: Cập nhật `docs/06-design/user-flows.md` + tick `[x]`.
- [x] **`TASK-215`** **Interactive Leaflet Route Canvas** *(@HaDangHuy - 18/12/2026)*
  - **Feature**: #32
  - **Target Files**: `frontend/src/features/plan/MapPanel.tsx`
  - **Acceptance Criteria**: Hiển thị markers cho các điểm dừng bằng **Leaflet** (CartoDB Voyager mặc định + nút chuyển lớp Vệ tinh Esri World Imagery miễn phí), vẽ tuyến đường nối giữa các điểm, liên kết mở Google Maps trực tiếp trong popup, header dùng icon bản đồ gọn gàng (bỏ chú thích đáy).
  - **Docs & Tracking**: Cập nhật `docs/06-design/user-flows.md` + tick `[x]`.

### Sprint 3 — Interactive Timeline & Consensus Header
- [x] **`TASK-314`** **Interactive Timeline Component (Draggable Stop Cards)** *(@HaDangHuy - 18/12/2026)*
  - **Feature**: #33
  - **Target Files**: `frontend/src/features/plan/TimelinePanel.tsx`, `frontend/src/features/plan/PrepStageView.tsx`
  - **Acceptance Criteria**: Sắp xếp thứ tự điểm dừng, tab Tổng Quan (vé máy bay/lưu trú bấm mới mở chi tiết) và Ngày 1–3 gọn nhẹ (bỏ đếm `2/6`).
  - **Docs & Tracking**: Cập nhật `docs/06-design/user-flows.md` + tick `[x]`.
- [x] **`TASK-316`** **Macro Lock & Final Confirmation Header UI** *(@HaDangHuy - 18/12/2026)*
  - **Feature**: #12, #15
  - **Target Files**: `frontend/src/features/plan/TimelinePanel.tsx`, `frontend/src/features/plan/exportHelpers.ts`
  - **Acceptance Criteria**: Hiển thị nút "Chốt Khung Chính" (ở cuối Phần 1 & 2 Macro Plan) và nút "Khóa lịch" (Final Lock) trên header dành riêng cho Host, mở khóa 2 nút Xuất PDF và Lưu lịch (.ics) thiết kế cân bằng nhau.
  - **Docs & Tracking**: Cập nhật `docs/06-design/user-flows.md` + tick `[x]`.
