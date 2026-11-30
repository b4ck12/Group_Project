# TripMate — Interactive Collaborative Travel Planning (`fe_demo`)

> Bản mẫu giao diện tương tác được xây dựng bằng **React + TypeScript + Vite + Tailwind CSS + Leaflet (OpenStreetMap)**.
> Đồng bộ toàn bộ giữa Landing Page và Workspace theo hệ thống **Warm Linen (`#faf7f2`) / Warm Sand (`#f4efe6`) / Deep Navy (`#12305c`)** với phông **`Geist` & `Geist Mono`**, ảnh Wikimedia Commons xác thực vùng **Việt Nam + ASEAN + Thế giới**, dữ liệu kịch bản chuẩn hóa tại `src/data/mockTest.json` và trợ lý nhóm **`@TripMate`**.

## Khởi chạy nhanh

```powershell
cd design/fe_demo
npm run dev
```

Mở `http://localhost:3000`.

## Các nâng cấp cốt lõi

1. **Landing Page tinh gọn & đồng bộ thực tế**:
   * Trình bày 16 điểm đến kèm ảnh nhiếp ảnh mở Wikimedia Commons có đối soát chất lượng và trang nguồn `credits.html`.
   * Ảnh Hero Workspace `2x` Retina PNG (`assets/img/workspace-hero-real.png`), 3 cột tính năng cốt lõi (`#features`), thích ứng thời tiết mưa (`#spotlight`), quy trình 3 bước (`#workflow`) và Footer nền Warm Sand đồng bộ.
   * Bộ chọn phạm vi **Kỳ nghỉ nhiều ngày** (`VACATION`) và **Dã ngoại trong ngày** (`DAY_HANGOUT`).
2. **Bảng Chuẩn Bị Hợp Nhất & Cơ chế Ready Check**:
   * Gộp thành **1 bảng chuẩn bị duy nhất**: ô điểm đến có thể để trống (nếu chưa biết đi đâu, `@TripMate` tự gợi ý 3 điểm), **Thời gian đi** và **Thời gian có thể sắp xếp để đi** nhập tự do, **Phong cách chuyến đi** hỗ trợ chọn chip hoặc tự gõ.
   * Cơ chế **Chốt ý kiến ban đầu (Ready Check)** kiểu lobby game trước khi mở khóa nút gọi `@TripMate` tìm kiếm và tính toán khung ngày giờ phù hợp.
   * Tìm vé máy bay, giờ bay và ghi nhận lưu ý ăn uống/sức khỏe được xử lý trực tiếp trong khung **Chat**.
3. **Giao tiếp hai chiều `@TripMate` (Chat $\leftrightarrow$ Bảng giữa)**:
   * `@TripMate` đọc đồng thời **ngữ cảnh đoạn chat gần nhất** và **trạng thái Bảng giữa** (`planStage`, `prepState`, `readyMembers`, `proposals`, `activeDayTab`, `activeStopId`) để tự nhận biết nhóm đang ở bước nào / trạm nào.
   * Trên từng điểm dừng (mở tuần tự `2/6 -> 7/6` ở Ngày 1 và `1/3` ở Ngày 2–3), thành viên bấm **Thích / Không thích** hoặc gửi **Góp ý / Đề xuất quán khác cho `@TripMate`** để AI xem xét và bổ sung phương án mới cho nhóm chọn tiếp.
4. **Đồng thuận hai giai đoạn & Lịch sử phiên bản `v1 -> v2 -> v3`**:
   * Chốt hướng đi chính trước khi mở danh sách điểm dừng chi tiết 3 ngày.
   * Khóa bản chính thức `Plan v2` mở khóa xuất PDF và tải `.ics`; khi mưa lúc 15:30, hệ thống nhân bản `v2 -> v3`, gắn nhãn bỏ qua cho điểm ngoài trời và chèn điểm trong nhà **Nhà Cổ Tấn Ký (cách 300m)** trong `PlanHistoryModal`.
