# 📐 Wireframes — Bố Cục 3 Cột Desktop & Mobile Bottom Tabs (TASK-010)

## 1. Desktop Split-Screen (`>= 1024px`, `WorkspaceDock`)

```text
┌──────────────────────────────────────────────────────────────────────────────────────────────────┐
│ NAVBAR: [Logo] [Room Switcher v] | Phòng nhóm · Nhật ký · Checklist · Quán lý | [Avatar]         │
├──────────────────────────┬─────────────────────────────────────────────┬─────────────────────────┤
│ PANE 1: Thảo luận nhóm   │ PANE 2: Chủ đề & Hướng đi / Lịch trình      │ PANE 3: [🗺️] · 28°C     │
│ [👑AN][MN][HY]  [Split/👁️]│ [Khóa lịch] [Split/👁️]                    │              [Split/👁️] │
├──────────────────────────┼─────────────────────────────────────────────┼─────────────────────────┤
│                          │ (Nền cuộn Warm Sand #f4efe6)                │                         │
│ [👑] An 09:00            │ ┌─────────────────────────────────────────┐ │   Leaflet / Mapbox      │
│  "Nhờ @TripMate gợi ý"   │ │ Phần 1 · Hướng đi tổng thể [Mở chi tiết]│ │   • Markers (1, 2, 3)   │
│                          │ │  [ Di sản Phố Cổ & Ẩm thực     [👍 3] ] │ │   • Route polyline      │
│ @TripMate 09:02          │ │  [ Biển Đảo Cù Lao Chàm        [👍  ] ] │ │   • [+] [-] [Reset]     │
│  [▸ Chi tiết xử lý (3)]  │ │  + Góp ý / Đề xuất hướng đi             │ │                         │
│                          │ └─────────────────────────────────────────┘ │                         │
│                          │ ┌─────────────────────────────────────────┐ │                         │
│                          │ │ Phần 2 · Chủ đề từng ngày               │ │                         │
│                          │ │  Ngày 1 · Di sản Phố Cổ        [👍 2]   │ │                         │
│                          │ │  + Góp ý / Sửa chủ đề Ngày 1            │ │                         │
│                          │ └─────────────────────────────────────────┘ │                         │
│                          │                         [Chốt Khung Chính →]│                         │
├──────────────────────────┴─────────────────────────────────────────────┴─────────────────────────┤
│ [📋] [@] [😊] [ Nhắn với nhóm hoặc gắn @TripMate...            [➤] ]   │ (Không có chú thích đáy)│
└────────────────────────────────────────────────────────────────────────┴─────────────────────────┘
```

## 2. Mobile Single-Pane & Sticky Bottom Bar (`< 1024px`)

```text
┌───────────────────────────────────────┐
│ NAVBAR: [Logo] [Room v]     [Avatar]  │
├───────────────────────────────────────┤
│                                       │
│   Active Pane (Chat / Timeline / Map) │
│   • Cuộn độc lập trong flex-1 min-h-0 │
│   • Ảnh địa điểm object-contain       │
│   • Link Google Maps mở trực tiếp     │
│                                       │
├───────────────────────────────────────┤
│ [ 💬 Thảo luận ] [ 📅 Lịch trình ] [ 📍 Bản đồ ] │  <-- Sticky Bottom 3-Tab Bar
└───────────────────────────────────────┘
```
