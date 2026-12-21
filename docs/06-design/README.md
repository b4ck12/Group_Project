# 🎨 Design Docs — UI/UX & Design System (Sprint 0)
## Dự án: TripMate AI — Intelligent Group Activity & Travel Planning Platform

> Đây là **nguồn chân lý thiết kế (single source of truth)** cho toàn bộ giao diện người dùng của nền tảng TripMate AI.
> Được khởi tạo ở **Sprint 0** song song với Contract Session, định hình toàn bộ trải nghiệm cho cả 6 thành viên trước khi bắt tay vào code.

---

## 🔄 Quy Trình Triển Khai Thiết Kế (Design $\rightarrow$ Code)

```
TASK-009 (Design Tokens: Primary Blue, Accent Teal) ──► TASK-111 (Tailwind & shadcn Design System) ──► Mọi màn hình
TASK-010 (User Flows: Two-Stage Consensus & Living Itinerary) ──► Layout & Components (Interactive Timeline, Stop Cards)
TASK-011 (Hi-fi Mockups + Component Library + WCAG AA) ──► Figma & Specs cho Frontend Dev A & B
```

- **Nguyễn Minh Đức (FE Dev B)**: Định nghĩa design tokens (TASK-009), vẽ flowchart & wireframes (TASK-010), xây dựng mockup hi-fi và thư viện component (TASK-011).
- **Hà Đăng Huy (FE Dev A)**: Áp dụng design tokens vào dự án Vite + Tailwind (TASK-111) để dựng Dashboard, Interactive Timeline và Leaflet Map Canvas.
- **Đối chiếu tại Integration Day**: Cuối mỗi Sprint, kiểm tra đối chiếu giao diện thực tế với mockup thiết kế để tránh lệch pixel và sai sót trải nghiệm người dùng.

---

## 📁 Cấu Trúc Thư Mục Tài Liệu Thiết Kế

```
docs/06-design/
├── README.md            ← File này: Tổng quan & Quy trình thiết kế
├── design-tokens.md     ← Bảng màu (Primary Blue #12305c, Accent Teal #186c8e), Typography, Spacing, Radius (TASK-009)
├── user-flows.md        ← Flowchart các luồng: Two-Stage Consensus, 1-Click Swap, Living Itinerary khi trời mưa (TASK-010)
├── wireframes/          ← Wireframe từng màn hình: Room Chat, Timeline, Voting Cards, Leaflet Map Canvas (TASK-010)
└── mockups.md           ← Link Hi-fi mockups trên Figma + Checklist kiểm tra tương phản WCAG AA (TASK-011)
```

---

## 🧭 Các Luồng Trải Nghiệm Cốt Lõi Phải Cover (User Flows)

1. **Đăng nhập / Đăng ký (Email, Google OAuth2 & Facebook OAuth2)** $\rightarrow$ Hỗ trợ form **Đăng ký** (Tên hiển thị, Email, Mật khẩu $\ge 8$ ký tự, Xác nhận mật khẩu), Quên/Đặt lại mật khẩu (`/reset-password`), chỉnh sửa **Avatar** & cài đặt cá nhân $\rightarrow$ **Danh sách phòng & Chọn phạm vi** (`DAY_HANGOUT` hoặc `VACATION`).
2. **Khởi tạo phòng & Mời bạn bè qua Link** $\rightarrow$ Quản lý thành viên (Host vs Member).
3. **Pha 1: Chủ đề & Hướng đi (Macro Plan) + Phụ lục Chuẩn bị trong Chat** $\rightarrow$ Vào thẳng danh sách phương án hoàn chỉnh (**Phần 1 · Hướng đi tổng thể** và **Phần 2 · Chủ đề từng ngày**, bỏ ký hiệu A/B/C/D). Khi cần điều chỉnh thông số ban đầu (Điểm đến, Thời lượng, Thời gian rảnh, Ngân sách, Sở thích), mở **Phụ lục · Chuẩn bị chuyến đi** ngay trong khung Chat để gửi thẳng cho `@TripMate`.
4. **Pha 2: Dòng thời gian tương tác theo ngày (`Tổng Quan` / `Ngày 1–3`)** $\rightarrow$ Chỉ dùng nút **Thích** (bỏ Dislike) và ô **Góp ý / Đề xuất cho `@TripMate`**; ảnh hiển thị nguyên tỉ lệ (`object-contain`) kèm link **Google Maps**, có nút **Mở chi tiết / Thu gọn** (`showAllPlanDetails`), và rổ dự phòng 1-Click Swap.
5. **Chốt Kế Hoạch Chính Thức (Final Lock - Consensus 2)** $\rightarrow$ Bản đồ cụm (header dùng icon bản đồ, bỏ chú thích dưới đáy bản đồ) $\rightarrow$ Hai nút **Xuất PDF** và **Lưu lịch (.ics)** thiết kế cân bằng nhau.
6. **Lịch trình Động (Living Itinerary)** $\rightarrow$ Nhân bản lịch sử `v2 -> v3` và thông báo thích ứng khi đổi sang điểm có mái che lúc trời mưa.
7. **Nhật ký chuyến đi (Memories)** $\rightarrow$ Dòng thời gian gọn nhẹ, tích hợp nút kính lúp tìm kiếm kiểu Facebook (ẩn thanh tìm kiếm và bộ lọc nâng cao mặc định, bấm vào mới mở). Không có gói VIP, nạp token hay cổng thanh toán trực tuyến.
8. **Hệ thống Quản trị 2 cấp (Dual-Admin RBAC)**:
   - **Room Admin / Trưởng nhóm (`/room-admin`)**: Quản lý phòng chuyến đi (duyệt yêu cầu xin vào, link mời `/join/:code`, phân quyền Host/Member/Viewer).
   - **Web / System Admin (`/admin`)**: Bảng điều khiển toàn hệ thống dành riêng cho `SystemRole.ADMIN` (giám sát người dùng, tất cả phòng chuyến đi, WebSocket online và lưu lượng AI Token).

---

## 📐 Nguyên Tắc Thiết Kế Bắt Buộc & Tiêu Chuẩn Giao Diện (App Design Standards)

### 1. Bố Cục Flexbox & Grid Hiện Đại (Flexbox-First Standard)
- **100% Flexbox & CSS Grid**: Mọi layout từ Header, Sidebar, Room Chat, Timeline Cards đến Map Toolbar đều xây dựng bằng `display: flex` hoặc CSS Grid. Tuyệt đối không dùng hardcoded pixel layout hoặc absolute positioning cho cấu trúc chính.
- **Fluid & Adaptive Growth**: Tận dụng các thuộc tính `flex: 1`, `flex-wrap: wrap`, `gap-4`, `justify-between` để các khối giao diện tự co giãn tự nhiên theo tỷ lệ khung hình.

### 2. Tiêu Chuẩn Đáp Ứng Đa Thiết Bị (Fully Responsive Multi-Screen Specs)
- **Mobile-First (`< 1024px`, 375px — 1023px)**:
  - Khóa chiều cao không gian phòng nhóm theo viewport để từng bảng cuộn độc lập.
  - Thanh chuyển **3 tab cố định ở cạnh dưới màn hình** (*Thảo luận* | *Lịch trình* | *Bản đồ*) giúp chuyển nhanh giữa 3 bảng từ mọi vị trí mà không cần cuộn lên đầu.
  - Kích thước touch target $\ge 44 \times 44$\,px.
- **Desktop & Ultra-wide ($\ge 1024px$)**:
  - Giao diện Split-Pane 3 cột đồng thời (`WorkspaceDock`): Cột 1 (Thảo luận nhóm + Avatar vương miện Trưởng nhóm + Phụ lục Chuẩn bị) — Cột 2 (Chủ đề & Hướng đi / Dòng thời gian) — Cột 3 (Canvas bản đồ Leaflet CartoDB Voyager & Vệ tinh).
  - Không reload trang, cập nhật realtime không layout shift (CLS < 0.1).

### 3. Modular Component Design (Thiết Kế Thành Phần Mô-Đun Hóa)
- **Độc lập và Tái sử dụng**: Mỗi UI component (ví dụ: `StopCard`, `HotelBookingBadge`, `VotingActionGroup`) là một mô-đun độc lập, nhận props rõ ràng.
- **Thẻ hiển thị đối tác du lịch**: Hỗ trợ badge hiển thị nguồn giá và phòng từ các đối tác tích hợp (**Google Maps, Google Hotels, TripAdvisor, Airbnb, Trip.com, Hotels.com, Trivago, Expedia**).
- **Đầy đủ 6 trạng thái Component**: Default, Hover, Active, Disabled, Loading (Skeleton), Empty, Error.
- **Design Tokens là nguồn sự thật**: Tuyệt đối không hardcode mã màu hex; luôn dùng token class của Tailwind (`bg-primary-blue`, `text-accent-teal`).
- **Tiêu chuẩn Tiếp cận (WCAG AA)**: Tỷ lệ tương phản văn bản $\ge 4.5:1$, hỗ trợ điều hướng bàn phím (Keyboard navigation).
- **Hỗ trợ Đa ngôn ngữ (i18n)**: Toàn bộ text nhúng qua `I18nProvider` Context + `locales/{vi,en}.json` (Tiếng Việt và English).

### 4. Triết Lý Công Kỹ Nghệ: Dễ Maintain, Dễ Dev, Dễ Hiểu
- 🛠️ **Dễ Maintain**: Component nhỏ gọn ($\le 120$ dòng JSX), tách biệt styling và logic hooks.
- 💻 **Dễ Dev**: Mock Service Worker (MSW) cho phép render thử mọi trạng thái component mà không cần kết nối backend thật.
- 📖 **Dễ Hiểu**: Đặt tên component theo chức năng nghiệp vụ tự nhiên, tuân thủ Storybook/Figma design specs.
