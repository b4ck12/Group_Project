# 🔄 User Flows — Luồng Trải Nghiệm Người Dùng (TASK-010)
## Dự án: TripMate AI — Đồng bộ 100% với `design/fe_demo`

---

## 1. Tổng Quan Luồng Đồng Thuận 2 Giai Đoạn & Lịch Trình Động

```mermaid
flowchart TD
    A["1. Đăng ký / Đăng nhập & Chọn Phòng<br/>(VACATION hoặc DAY_HANGOUT)"] --> B["2. Vào Thẳng Phòng Nhóm (proposals)<br/>• Cột 1: Thảo luận + Phụ lục Chuẩn bị<br/>• Cột 2: Chủ đề & Hướng đi (Phần 1 & Phần 2)<br/>• Cột 3: Bản đồ (icon header)"]
    B --> C{"Cần sửa thông số ban đầu?"}
    C -- "Có" --> D["Mở Phụ lục · Chuẩn bị chuyến đi trong Chat<br/>(Điểm đến, Thời lượng, Lịch rảnh, Ngân sách, Sở thích)<br/>-> Gửi vào chat cho @TripMate"]
    D --> B
    C -- "Không" --> E["Nhóm bấm Thích (không Dislike) hoặc Góp ý cho @TripMate<br/>ở Phần 1 (Hướng đi) & Phần 2 (Chủ đề từng ngày)"]
    E --> F["Host bấm [Chốt Khung Chính] ở cuối Phần 2"]
    F --> G["3. Chi Tiết Ngày (Tổng Quan | Ngày 1..3)<br/>• Vé máy bay / Lưu trú bấm để mở chi tiết<br/>• PlanStop: Ảnh object-contain + Google Maps + Thích + Góp ý<br/>• Tùy chọn Mở chi tiết / Thu gọn (showAllPlanDetails)"]
    G --> H{"Cần đổi quán?"}
    H -- "Có" --> I["Mở Rổ Dự Phòng (1-Click Swap) hoặc Góp ý @TripMate"]
    I --> G
    H -- "Đủ điều kiện" --> J["Host bấm [Khóa lịch] -> Mở khóa [Xuất PDF] & [Lưu lịch (.ics)]"]
    J --> K{"Trời mưa / Biến cố thực tế?"}
    K -- "Có" --> L["Living Itinerary: Clone v2 -> v3<br/>Đánh dấu SKIPPED_ON_TRIP & chèn điểm mái che ADAPTED_ON_TRIP"]
```

---

## 2. Luồng Phụ: Đăng Ký, Avatar, Bạn Bè & Nhật Ký

1. **Đăng ký & Hồ sơ (`AuthModal` + `ProfileSettingsView`)**:
   - Đăng ký mới và đăng nhập qua `/api/v1/auth/register` & `/api/v1/auth/login` (**Tên hiển thị**, **Email**, **Mật khẩu**, **Xác nhận mật khẩu**) hoặc Google OAuth (không dùng tài khoản thử nghiệm mẫu trong bản sản phẩm).
   - Chỉnh sửa **Hồ sơ chi tiết** (ảnh bìa, ảnh đại diện tải từ máy, châm ngôn, giới thiệu bản thân, sở thích & lưu ý ăn uống tùy chỉnh, bộ sưu tập ảnh, bài viết cá nhân) và bật/tắt `showAllPlanDetails` (mặc định `false`).
   - Chuyển đổi ngôn ngữ **Tiếng Việt (`VI`) / English (`EN`)** qua `LanguageToggle` dạng hover-dropdown phẳng ngay trên thanh điều hướng (`Navbar`) hoặc trong **Cài đặt cá nhân (`ProfileSettingsView`)**, áp dụng cho Landing Page, AuthModal, Footer, Navbar và các màn hình Workspace (`Trips`, `Memories`, `Checklist`, `Friends`, `Profile/Settings`), lưu qua `localStorage` (`tripmate_locale`) và đồng bộ `html[lang]`.
   - Không có gói VIP, nạp token hay phương thức thanh toán.
2. **Bạn bè & Yêu cầu tham gia (`FriendsView` + `UserProfileModal` + `InviteModal`)**:
   - Tìm kiếm người dùng theo tên/email/mã `TMU-...` hiển thị danh sách kết quả kiểu Facebook (bấm vào từng người để mở `UserProfileModal` xem hồ sơ chi tiết, bài viết cá nhân và gửi lời mời kết bạn).
   - Người dùng nhập mã/link mời tham gia phòng (`join_by_code`) sẽ vào thẳng hoặc tạo `join_request` chờ Host duyệt tùy theo cấu hình phòng (đã bỏ chế độ khách xem qua `guest`).
3. **Nhật ký chuyến đi (`MemoriesView`)**:
   - Đăng bài chia sẻ kỷ niệm + đánh giá sao, thích và bình luận.
   - Nút kính lúp tìm kiếm kiểu Facebook: mặc định ẩn thanh tìm kiếm và bộ lọc nâng cao; bấm vào mới mở thanh nhập từ khóa và nút **Lọc** (chuyến đi, địa điểm).
4. **Mobile Responsive (`< 1024px`)**:
   - Khung làm việc khóa theo viewport (`h-[calc(100dvh-60px)]`), thanh chuyển **3 tab cố định ở đáy màn hình** (*Thảo luận* | *Lịch trình* | *Bản đồ*) giúp chuyển bảng từ mọi vị trí mà không cần cuộn lên đầu.
