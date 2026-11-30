# 🎨 Design Tokens & Theme Specification
## Dự án: TripMate AI — Intelligent Group Activity & Travel Planning Platform

> Tài liệu đặc tả Design Tokens theo yêu cầu **TASK-009** (Feature #29), được tổng hợp từ tài liệu thiết kế master **[DESIGN.md](../../design/DESIGN.md)** và 4 phong cách tham chiếu tại thư mục [`design/`](../../design).

---

## 📌 Tổng Quan Hệ Thống Tokens
Hệ thống Design Tokens của TripMate AI được đồng bộ thống nhất giữa Landing Page và Workspace (`design/fe_demo`), kết hợp hài hòa giữa:
1. **Airbnb**: Typography phân cấp rõ ràng, hình ảnh địa điểm chân thực, không dùng bóng đổ lem nhem.
2. **Campsite**: Nền giấy ấm áp Warm Linen (`#faf7f2`) & Warm Sand (`#f4efe6`), các thẻ trạng thái bo tròn Pill `9999px`.
3. **Amie**: Dòng thời gian tương tác, phản hồi Thích / Không thích trực tiếp trên từng phương án và đồng bộ hai chiều với `@TripMate`.
4. **Uber**: Trục nối di chuyển trực quan (Transit steps với cự ly & thời gian), thanh chốt cố định.

---

## 🎨 1. Bảng Màu Chuẩn (Color Tokens)

```typescript
export const colors = {
  // Brand Authorities & Accents
  brand: {
    navy: "#12305c",     // Primary Navy (Header, Primary CTA, Ready/Confirm actions)
    teal: "#186c8e",     // Accent Teal (Navigation active, highlights)
    ochre: "#d99726",    // Sunlit Ochre (Warm notes, warnings)
  },
  
  // Surfaces & Backgrounds (Warm Linen & Warm Sand)
  surface: {
    canvas: "#faf7f2",   // Warm Linen Canvas (Nền toàn bộ ứng dụng)
    sand: "#f4efe6",     // Warm Sand (Alternate section banding, Footer, subtle surfaces)
    pure: "#ffffff",     // Pure White (Stop Cards, Workspace Panes, Dialogs)
    border: "#dfd7c9",   // Warm Ash Border (Hairline 1px borders)
  },

  // Typography & Content
  content: {
    ink: "#182230",      // Ink Black (Headlines, prices)
    graphite: "#475569", // Graphite (Body text, chat messages)
    steel: "#64748b",    // Steel Muted (Timestamps, secondary notes)
  },

  // Consensus & Operational Statuses
  consensus: {
    moss: "#264e41",     // Serene Moss (Quorum reached, Liked, Final Lock)
    terracotta: "#bf5431", // Terracotta (Disliked, Weather alert / Skipped)
    ochre: "#d99726",    // Voting / Pending Ready
  }
} as const;
```

---

## 🔤 2. Typography & Phông Chữ

* **Phông chữ chủ đạo**: `'Geist', -apple-system, BlinkMacSystemFont, sans-serif` (áp dụng đồng nhất cho cả Landing Page và Workspace)
* **Phông chữ số & dữ liệu**: `'Geist Mono', ui-monospace, SFMono-Regular, Menlo, monospace`
* **Tracking âm**:
  * Display / Hero: `-0.03em`
  * Heading 1 (Section): `-0.025em`
  * Heading 2 (Day / Card): `-0.015em`

---

## 📐 3. Bo Góc & Khoảng Cách (Radius & Spacing)

* **Spacing Grid**: Bội số của `4px` (`4, 8, 12, 16, 20, 24, 32, 48, 64px`).
* **Border Radius**:
  * `pill`: `9999px` (Badges, Voting counters, Filter chips, User avatars)
  * `modal`: `16px` (Dialogs, Bottom-sheets, Drawers)
  * `card`: `12px` (Stop Cards, Media blocks, Chat log)
  * `control`: `8px` (Inputs, Buttons, Dropdown items)
  * `sm`: `4px` (Tags, Category indicators)

---

## 🔍 Xem Tài Liệu Chi Tiết

Để xem toàn bộ sơ đồ bố cục 3 cột (3-Pane Split-Screen), đặc tả từng component (Stop Voting Card, Transit Step, AI Chat Bubble), cấu hình `tailwind.config.js` và tiêu chuẩn WCAG AA, vui lòng xem tại:
👉 **[DESIGN.md](../../design/DESIGN.md)**
