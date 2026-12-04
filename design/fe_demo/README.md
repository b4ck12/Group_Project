# TripMate — Interactive Collaborative Travel Planning (`fe_demo`)

> Bản mẫu giao diện tương tác được xây dựng bằng **React + TypeScript + Vite + Tailwind CSS + Leaflet (OpenStreetMap)**.
> Đồng bộ toàn bộ giữa Landing Page và Workspace theo hệ thống **Warm Sand (`#f4efe6`) / Pure White (`#ffffff`) / Warm Linen (`#faf7f2`) / Deep Navy (`#12305c`)** với phông **`Be Vietnam Pro`**, ảnh Wikimedia Commons xác thực vùng **Việt Nam + ASEAN + Thế giới**, dữ liệu kịch bản chuẩn hóa tại `src/data/mockTest.json` và trợ lý nhóm **`@TripMate`**.

## Khởi chạy nhanh

```powershell
cd design/fe_demo
npm run dev
```

Mở `http://localhost:3000`.

## Các tính năng & cải tiến cốt lõi

1. **Landing Page, Đăng ký & Hồ sơ cá nhân**:
   * Trình bày 16 điểm đến kèm ảnh nhiếp ảnh mở Wikimedia Commons và bộ chọn phạm vi **Kỳ nghỉ nhiều ngày** (`VACATION`) / **Dã ngoại trong ngày** (`DAY_HANGOUT`).
   * Hỗ trợ **Đăng ký** (Tên hiển thị, Email, Mật khẩu, Xác nhận mật khẩu) và **Đăng nhập** ngay trên Navbar.
   * **Hồ sơ & Cài đặt**: Cho phép chỉnh sửa **Avatar** (tải ảnh hoặc chọn biểu tượng nhanh), tùy chọn `showAllPlanDetails` (mặc định thu gọn, bấm vào mới mở hoặc bật mở hết chi tiết cho cả Macro Plan & PlanStop). Hệ thống không có gói VIP, nạp token hay phương thức thanh toán.
2. **Thảo luận nhóm (`ChatPanel`) & Phụ lục Chuẩn bị chuyến đi**:
   * Gọn gàng, không nhồi thẻ chọn phương án hay chip gợi ý vào luồng chat; tích hợp bộ chọn **Biểu tượng cảm xúc (Emoji)** và icon **vương miện** trên avatar Trưởng nhóm.
   * **Phụ lục · Chuẩn bị chuyến đi**: Nằm thu gọn dạng biểu mẫu ngay cạnh ô nhập chat — người dùng điền nhanh Điểm đến, Thời lượng, Thời gian rảnh, Ngân sách, Sở thích rồi gửi thẳng vào chat để `@TripMate` tạo/cập nhật phương án ở bảng giữa.
3. **Bảng giữa 3 tầng màu & Đồng thuận tinh gọn (`TimelinePanel`)**:
   * Phân cấp tương phản rõ ràng: nền cuộn Warm Sand (`#f4efe6`) $\rightarrow$ thẻ Pure White (`#ffffff`, viền `#dfd7c9`) $\rightarrow$ hàng lồng Warm Linen (`#faf7f2`) kèm hiệu ứng hover rõ nét.
   * Vào thẳng danh sách phương án hoàn chỉnh (**Chủ đề & Hướng đi** tách rõ **Phần 1 · Hướng đi tổng thể** và **Phần 2 · Chủ đề từng ngày**, bỏ ký hiệu A/B/C/D, nút **Chốt Khung Chính** đặt gọn cuối trang).
   * Tương tác chỉ giữ **Thích** và ô **Góp ý / Đề xuất cho `@TripMate`** (bỏ nút Dislike); ảnh địa điểm hiển thị nguyên tỉ lệ (`object-contain`, `max-h-[420px]`) kèm link **Google Maps**.
   * **Tổng quan & Chi tiết ngày**: Bỏ đếm `2/6`, `1/3`, bỏ chú thích thừa; vé máy bay & lưu trú bấm vào mới xổ chi tiết; nút **Xuất PDF** và **Lưu lịch (.ics)** thiết kế cân bằng khi khóa lịch (`v2 -> v3` thích ứng mưa).
4. **Bản đồ (`MapPanel`), Nhật ký (`MemoriesView`) & Mobile Responsive**:
   * Header cột Bản đồ dùng icon bản đồ gọn gàng, bỏ thanh chú thích dưới đáy bản đồ.
   * **Nhật ký chuyến đi**: Giao diện dòng thời gian sạch, tích hợp nút kính lúp tìm kiếm kiểu Facebook (ẩn thanh tìm kiếm & bộ lọc mặc định, bấm vào mới mở).
   * **Responsive Mobile (`< 1024px`)**: Khóa khung làm việc theo chiều cao màn hình và đặt thanh chuyển **3 tab cố định ở cạnh dưới** (*Thảo luận* | *Lịch trình* | *Bản đồ*) giúp chuyển bảng từ mọi vị trí.
