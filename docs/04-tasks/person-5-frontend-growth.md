# 👤 Person 5 — Nguyễn Minh Đức (Frontend Dev B: AI Experience & Growth UI)

> **Người phụ trách**: **Nguyễn Minh Đức**  
> **Sở hữu**: Giao diện Room Chat thời gian thực & AI Token Streaming (TTFT $< 800$\,ms) kèm phụ lục Chuẩn bị chuyến đi, Emoji picker & avatar vương miện Trưởng nhóm, Thẻ xem trước lộ trình vĩ mô (Phần 1 & Phần 2), Thẻ bình chọn điểm dừng (Thích + Góp ý `@TripMate`, link Google Maps, kèm nút Rổ dự phòng 1-Click Swap), Thông báo thích ứng động khi trời mưa (Dynamic Adaptation Alert), Nhật ký chuyến đi (tìm kiếm kiểu Facebook ẩn bộ lọc mặc định), Design System (Tailwind/shadcn), Đa ngôn ngữ (i18n), và Admin Dashboard.  
> **Quy định tracking bắt buộc**: Sau khi hoàn thành code và test mỗi task, đổi `[ ]` thành `[x]` kèm link PR, ngày hoàn thành và cập nhật tài liệu kỹ thuật tương ứng theo [post-task-documentation.md](../01-workflow/post-task-documentation.md).

---

## 📊 Progress Tracker

| Sprint | Số Tasks | Đã hoàn thành | Trạng thái |
|:---:|:---:|:---:|:---:|
| **Sprint 0** | 4 Tasks | 4/4 | ✅ Hoàn thành |
| **Sprint 1** | 2 Tasks | 2/2 | ✅ Hoàn thành |
| **Sprint 2** | 0 Tasks (Hỗ trợ Chat Mock & User Flows) | 0/0 | ✅ Hoàn thành |
| **Sprint 3** | 2 Tasks | 2/2 | ✅ Hoàn thành |
| **Sprint 4** | 5 Tasks | 5/5 | ✅ Hoàn thành |
| **Tổng cộng** | **13 Tasks** | 13/13 | ✅ Hoàn thành 100% |

---

## 🛠️ Detailed Sprint Backlog

### Sprint 0 — MSW Streaming Mock, Design Tokens & Wireframes
- [x] **`TASK-005`** **MSW Mock Handlers Setup Cho Realtime AI Streaming** *(@NguyenMinhDuc - 13/12/2026)*
  - **Feature**: #34
  - **Target Files**: `frontend/src/mocks/handlers/ai.ts`, `frontend/src/mocks/handlers/index.ts`
  - **Acceptance Criteria**: Giả lập gửi từng chunk token (TTFT $< 800$\,ms) và broadcast sự kiện `plan:updated` cho chat UI testing mà không cần backend thật.
  - **Docs & Tracking**: Cập nhật `frontend/src/mocks/` + tick `[x]`.
- [x] **`TASK-009`** **Design Tokens & Design System Spec** *(@NguyenMinhDuc - 13/12/2026)*
  - **Feature**: #29
  - **Target Files**: `docs/06-design/design-tokens.md`, `frontend/src/styles/theme.ts`, `frontend/tailwind.config.js`
  - **Acceptance Criteria**: Chốt bảng màu Primary Navy (`#12305c`), Warm Sand (`#f4efe6`), Warm Linen (`#faf7f2`), Accent Teal (`#186c8e`), typography, radius, shadow; mapping sang Tailwind và `theme.ts`.
  - **Docs & Tracking**: Cập nhật `docs/06-design/design-tokens.md` + tick `[x]`.
- [x] **`TASK-010`** **User Flows & Wireframes (Two-Stage Consensus & Dynamic Living Itinerary)** *(@NguyenMinhDuc - 13/12/2026)*
  - **Feature**: #12, #15, #16
  - **Target Files**: `docs/06-design/user-flows.md`, `docs/06-design/wireframes/workspace-3pane.md`
  - **Acceptance Criteria**: Flowchart và wireframe đầy đủ: Room Chat + Phụ lục Chuẩn bị $\rightarrow$ Chốt Khung Chính $\rightarrow$ Stop Voting (Thích + Góp ý) $\rightarrow$ 1-Click Swap $\rightarrow$ Khóa lịch $\rightarrow$ On-Trip Edit khi trời mưa.
  - **Docs & Tracking**: Cập nhật `docs/06-design/user-flows.md` + tick `[x]`.
- [x] **`TASK-011`** **Hi-fi Mockups, Thư Viện Component & Tiêu Chuẩn WCAG AA** *(@NguyenMinhDuc - 13/12/2026)*
  - **Feature**: #29
  - **Target Files**: `docs/06-design/mockups.md`, `frontend/src/components/` (`Navbar.tsx`, `Footer.tsx`, `WorkspaceDock.tsx`, `workspaceDockUtils.ts`, `CustomSelect.tsx`, `CustomDatePicker.tsx`, `PlanningBar.tsx`)
  - **Acceptance Criteria**: Dựng component variants (`Button`, `Card`, `Modal`, `ProgressBar`), responsive trên mobile/desktop, độ tương phản đạt chuẩn WCAG AA.
  - **Docs & Tracking**: Cập nhật `docs/06-design/mockups.md` + tick `[x]`.

### Sprint 1 — Landing Page & i18n
- [x] **`TASK-114`** **Landing Page & Hero Showcase** *(@NguyenMinhDuc - 17/12/2026)*
  - **Feature**: #30
  - **Target Files**: `frontend/src/features/landing/LandingPage.tsx`, `frontend/src/components/Navbar.tsx`, `frontend/src/components/Footer.tsx`
  - **Acceptance Criteria**: Giới thiệu nền tảng TripMate AI, mô phỏng luồng Two-Stage Consensus và các nút Call-to-Action (Đăng ký / Đăng nhập / Vào phòng mẫu).
  - **Docs & Tracking**: Cập nhật `docs/06-design/user-flows.md` + tick `[x]`.
- [x] **`TASK-115`** **i18n Setup (Tiếng Việt & English)** *(@NguyenMinhDuc - 17/12/2026)*
  - **Feature**: #31
  - **Target Files**: `frontend/src/i18n/` (`index.tsx`, `context.ts`), `frontend/src/locales/` (`vi.json`, `en.json`)
  - **Acceptance Criteria**: Header language toggle chuyển đổi toàn bộ ngôn ngữ giao diện mượt mà.
  - **Docs & Tracking**: Cập nhật `docs/06-design/user-flows.md` + tick `[x]`.

### Sprint 3 — Granular Stop Voting Cards & Packing Checklist UI
- [x] **`TASK-315`** **Candidate Stop Voting Cards, Progressive Unlock & Backup Options UI** *(@NguyenMinhDuc - 17/12/2026)*
  - **Feature**: #35
  - **Target Files**: `frontend/src/features/plan/TimelinePanel.tsx`, `frontend/src/features/plan/AlternativeOptionsModal.tsx`
  - **Acceptance Criteria**: Thẻ trạm hiển thị danh sách các ứng viên đạt chuẩn (`candidate_options`) với ảnh nguyên tỉ lệ (`object-contain`), link Google Maps, nút **Thích** (không có Dislike), ô **Góp ý / Đề xuất cho `@TripMate`** và tùy chọn **Mở chi tiết / Thu gọn** (`showAllPlanDetails`); kèm modal rổ dự phòng (`backup_options`) 1-Click Swap.
  - **Docs & Tracking**: Cập nhật `docs/06-design/user-flows.md` + tick `[x]`.
- [x] **`TASK-317`** **Packing Checklist UI Screen** *(@NguyenMinhDuc - 17/12/2026)*
  - **Feature**: Checklist
  - **Target Files**: `frontend/src/features/checklist/ChecklistView.tsx`
  - **Acceptance Criteria**: Checklist hành lý thông minh tương tác check/uncheck, thêm/xóa đồ dùng cá nhân.
  - **Docs & Tracking**: Cập nhật `docs/06-design/user-flows.md` + tick `[x]`.

### Sprint 4 — Realtime AI Chat, Dynamic Adaptation Alert & Admin Dashboard
- [x] **`TASK-406`** **Realtime Room Chat & Token Streaming UI** *(@NguyenMinhDuc - 17/12/2026)*
  - **Feature**: #34
  - **Target Files**: `frontend/src/features/chat/ChatPanel.tsx`, `frontend/src/lib/wsClient.ts`
  - **Acceptance Criteria**: Stream từng token phản hồi của AI qua WebSockets với TTFT $< 800$\,ms, hiển thị typing indicator, icon vương miện trên avatar Trưởng nhóm, bảng Emoji, phụ lục biểu mẫu Chuẩn bị chuyến đi (không có chip gợi ý hay thẻ chọn phương án trong luồng chat).
  - **Docs & Tracking**: Cập nhật `api-design-guide.md` + tick `[x]`.
- [x] **`TASK-407`** **Macro Roadmap Preview Card Renderer** *(@NguyenMinhDuc - 17/12/2026)*
  - **Feature**: #12
  - **Target Files**: `frontend/src/features/plan/TimelinePanel.tsx`, `frontend/src/features/plan/PrepStageView.tsx`
  - **Acceptance Criteria**: Hiển thị đề xuất khung vĩ mô tách rõ Phần 1 (Hướng đi) & Phần 2 (Chủ đề ngày), bỏ A/B/C/D, nút **Thích** + **Góp ý cho `@TripMate`** và nút **Chốt Khung Chính** cho Host.
  - **Docs & Tracking**: Cập nhật `docs/06-design/user-flows.md` + tick `[x]`.
- [x] **`TASK-408`** **Dynamic On-The-Go Alert & Swap Notification UI** *(@NguyenMinhDuc - 17/12/2026)*
  - **Feature**: #16
  - **Target Files**: `frontend/src/features/plan/TimelinePanel.tsx`, `frontend/src/features/plan/MapPanel.tsx`
  - **Acceptance Criteria**: Khi có thành viên đổi điểm do trời mưa, UI hiện thông báo toast và tự động cập nhật thẻ điểm dừng mới trên timeline và bản đồ.
  - **Docs & Tracking**: Cập nhật `docs/06-design/user-flows.md` + tick `[x]`.
- [x] **`TASK-409`** **Dish Recommendations & Multi-Stage Plan History UI** *(@NguyenMinhDuc - 17/12/2026)*
  - **Feature**: #40
  - **Target Files**: `frontend/src/features/plan/FoodModal.tsx`, `frontend/src/features/plan/PlanHistoryModal.tsx`, `frontend/src/lib/mappers.ts`
  - **Acceptance Criteria**: Hiển thị danh sách món ăn gợi ý đặc sản và món ăn trong quán theo sở thích/chế độ ăn của từng thành viên (chay, không cay, dị ứng); giao diện so sánh 3 mốc lịch trình (Initial do AI gợi ý vs Finalized sau khi vote vs Ongoing thay đổi lúc đi).
  - **Docs & Tracking**: Cập nhật `docs/06-design/user-flows.md` + tick `[x]`.
- [x] **`TASK-410`** **Admin Dashboard UI Screen** *(@NguyenMinhDuc - 17/12/2026)*
  - **Feature**: #41
  - **Target Files**: `frontend/src/features/admin/AdminView.tsx`
  - **Acceptance Criteria**: Thống kê số phòng hoạt động, token tiêu thụ, cache hit rate và thời gian phản hồi API.
  - **Docs & Tracking**: Cập nhật `api-design-guide.md` + tick `[x]`.
- [x] **`TASK-416` (FE-B)** **Trip Memories Feed & Facebook-style Search UI** *(@NguyenMinhDuc - 17/12/2026)*
  - **Feature**: #46
  - **Target Files**: `frontend/src/features/memories/MemoriesView.tsx`
  - **Acceptance Criteria**: Giao diện Nhật ký chuyến đi kèm nút tìm kiếm kiểu Facebook (ẩn thanh tìm kiếm & bộ lọc mặc định, bấm vào mới mở).
