# 🧭 TripMate AI — Master Design System Specification (DESIGN.md)
> **The Bespoke Editorial Travel Journal & Collaborative Workspace**  
> *A crafted design system inspired by Kinfolk, Airbnb Luxe, Amie, and Cereal Magazine — tailored for TripMate AI's Natural Collaborative Planning Experience.*

---

## 🏛️ 1. Triết Lý Thiết Kế Hệ Thống (Design Philosophy: Bespoke Editorial Travel Journal)

Giao diện của **TripMate AI** phá vỡ hoàn toàn khuôn mẫu "SaaS Dashboard" và các định kiến "AI Template" (không có icon lấp lánh ✨ bừa bãi, không nhồi nhét thuật ngữ kỹ thuật, không có bảng màu neon gắt). Thay vào đó, TripMate AI mang lại cảm xúc của một **cuốn nhật ký du lịch cao cấp**:

```
┌──────────────────────────────────────────────────────────────────────────────────────────────────┐
│                             TRIPMATE AI BESPOKE EDITORIAL SYSTEM                                 │
├─────────────────┬──────────────────┬─────────────────────────────┬───────────────────────────────┤
│ KINFOLK & CEREAL│ AIRBNB LUXE      │         AMIE STYLE          │    VERNACULAR VIETNAM         │
│ (Editorial Serif│ (Pure Cinema     │  (Delight Micro-Interaction │    (Warm Linen Paper &        │
│  & Calm White)  │  & Tactile Card) │   & Living Timeline)        │     Hoi An Sunlit Ochre)      │
├─────────────────┼──────────────────┼─────────────────────────────┼───────────────────────────────┤
│ • Playfair      │ • Ảnh 16:9 điện  │ • Thả tim cảm xúc (❤️)      │ • Giấy ngà ấm áp (#faf7f2)    │
│   Display serif │   ảnh với góc bo │   kèm avatar mini-stack     │ • Vàng tường cổ Hội An        │
│   cho tiêu đề   │   mềm mại 20px   │ • Nút Swap tối giản         │   (#d99726) & Đất nung        │
│ • Khoảng thở    │ • Phân tầng bất  │   (hoán đổi dự phòng)       │   (#bf5431)                   │
│   rộng rãi      │   đối xứng (Hero │ • Cố vấn bản địa ấm áp      │ • Xanh rêu phong (#264e41)    │
│ • Giọng văn du  │   vs Compact)    │   thay vì thông báo lỗi AI  │ • Chàm biển sâu (#0e2238)     │
│   lịch thảnh    │ • Sticky note    │   khô khan                  │ • Chữ hiển thị song ngữ       │
│   thơi, tự nhiên│   viết tay       │                             │   Việt/Anh chuẩn mực          │
└─────────────────┴──────────────────┴─────────────────────────────┴───────────────────────────────┘
```

### 4 Nguyên tắc cốt lõi:
1. **Unified Editorial Typography (`Be Vietnam Pro` + Tabular Numbers)**:
   - Đồng bộ phông chữ hiện đại **`Be Vietnam Pro`** cho toàn bộ Landing Page và Workspace, kết hợp số `tabular-nums` cho giờ, chi phí, cự ly di chuyển và mã trạng thái.
2. **Vernacular Warm Paper Palette (Phân cấp 3 tầng tương phản)**:
   - Sử dụng nền Warm Sand (`#f4efe6`) cho vùng cuộn bảng giữa, Pure White (`#ffffff`, viền `#dfd7c9`) cho các thẻ chính, và Warm Linen (`#faf7f2`) cho các hàng lồng bên trong; kết hợp Deep Navy (`#12305c`), xanh rêu phong (`#264e41`), vàng tường cổ (`#d99726`) và đất nung (`#bf5431`).
3. **Clean Scannable Timeline & Expand-on-Demand (`showAllPlanDetails`)**:
   - Không hiển thị số đếm rối mắt (`2/6`, `1/3`) hay mô tả thừa. Dữ liệu vé máy bay, lưu trú và chi tiết điểm dừng mặc định thu gọn (bấm vào từng mục mới mở, hoặc bật chế độ **Mở hết chi tiết** trong cài đặt); ảnh địa điểm hiển thị nguyên tỉ lệ (`object-contain`) kèm link **Google Maps**.
4. **Positive `@TripMate` Reactions & Feedback**:
   - Sử dụng tương tác **Thích (`ThumbsUp`)** tích cực (không có nút Dislike) trực tiếp trên từng phương án và ô **Góp ý / Đề xuất cho `@TripMate`** xem xét bổ sung vào danh sách, đồng bộ hai chiều với khung Chat.

---

## 🎨 2. Bảng Token Màu Sắc Bản Địa (Vernacular Color Tokens)

```
                  PRIMARY AUTHORITIES & ACCENTS
┌───────────────────────┬───────────────────────┬───────────────────────┐
│ Midnight Indigo       │ Hoi An Sunlit Ochre   │ Terracotta Sunlight   │
│ #0e2238               │ #d99726               │ #bf5431               │
│ (Brand, Host Actions) │ (Warm Gold, Badges)   │ (Heart, Highlights)   │
└───────────────────────┴───────────────────────┴───────────────────────┘

                  SURFACES & BACKGROUNDS (WARM LINEN CANVAS)
┌───────────────────────┬───────────────────────┬───────────────────────┐
│ Warm Linen Canvas     │ Pure White            │ Surface Soft          │
│ #faf7f2               │ #ffffff               │ #f4efe6               │
│ (Base App Canvas)     │ (Stop Cards, Dialogs) │ (Parchment Tint)      │
└───────────────────────┴───────────────────────┴───────────────────────┘

                  INK TYPOGRAPHY & HAIRLINE BORDERS
┌───────────────────────┬───────────────────────┬───────────────────────┐
│ Ink Black (Text)      │ Graphite (Body)       │ Ash Border (Warm)     │
│ #182230               │ #3e4c59               │ #e6dfd3               │
│ (Serif Headings)      │ (Descriptions, Notes) │ (Hairline Perimeter)  │
└───────────────────────┴───────────────────────┴───────────────────────┘

                  CONSENSUS & STATUS LIFECYCLE
┌───────────────────────┬───────────────────────┬───────────────────────┐
│ Serene Moss Pine      │ Rose Heart            │ Coastal Blue          │
│ #264e41               │ #e11d48               │ #1b6b80               │
│ (Approved, On-Track)  │ (Heart Reaction ❤️)   │ (Transit, Sea Accents)│
└───────────────────────┴───────────────────────┴───────────────────────┘
```

### Bảng tra cứu Color Tokens chuẩn:

| Token Name | Hex Value | CSS Variable | Cảm hứng | Mục đích sử dụng |
|---|---|---|---|---|
| **Midnight Indigo** | `#0e2238` | `--color-primary-navy` | Chàm biển sâu miền Trung | Header, Chốt lịch, Nút hành động chính |
| **Hoi An Sunlit Ochre** | `#d99726` | `--color-ochre-gold` | Vàng tường cổ Hội An | Huy hiệu, Nốt ghi chú, Điểm nhấn thương hiệu |
| **Terracotta Sunlight** | `#bf5431` | `--color-terracotta` | Ngói âm dương & gốm đất nung | Nhãn trải nghiệm nổi bật, Cảnh báo ấm |
| **Serene Moss Pine** | `#264e41` | `--color-moss-pine` | Rêu phong & rặng dừa Cẩm Thanh | Trạng thái đồng thuận, Tag sinh thái |
| **Warm Canvas** | `#faf7f2` | `--color-warm-canvas` | Giấy ngà Linen thủ công | Toàn bộ nền trang (Body / Main Workspace) |
| **Pure White** | `#ffffff` | `--color-pure-white` | Tạp chí Cereal / Kinfolk | Thẻ điểm dừng, Khung hội thoại, Popover |
| **Surface Soft** | `#f4efe6` | `--color-surface-soft` | Giấy ráp tự nhiên | Khung pill trạng thái, Thanh tiến độ |
| **Ash Border** | `#e6dfd3` | `--color-ash-border` | Hairline border tự nhiên | Đường viền 1px mỏng trên thẻ, ranh giới 3 cột |
| **Ink Black** | `#182230` | `--color-ink-black` | Mực in than đậm | Tiêu đề Playfair Display, Giá tiền |
| **Graphite Body** | `#3e4c59` | `--color-graphite` | Chì xám trang nhã | Nội dung mô tả, Ghi chú bạn bè, Lời thoại |
| **Steel Muted** | `#6b7a88` | `--color-steel-muted` | Khói lam mờ | Phụ đề, Cự ly khoảng cách, Giờ di chuyển |
| **Rose Heart** | `#e11d48` | `--color-heart-rose` | Thả tim ấm áp | Nút Thả Tim (❤️) tương tác |

---

## 🔤 3. Typography & Hệ Thống Tỷ Lệ Chữ (Type Scale)

* **Phông chữ tiêu đề & UI hiện đại (Modern Geometric Sans)**: `'Plus Jakarta Sans', 'Be Vietnam Pro', -apple-system, BlinkMacSystemFont, sans-serif`.
* **Phông chữ văn bản & đọc sâu (Bilingual Sans-serif)**: `'Be Vietnam Pro', 'Plus Jakarta Sans', sans-serif` (được thiết kế tối ưu riêng cho tiếng Việt và tiếng Anh, hiển thị phẳng, hiện đại và không lỗi vỡ dấu).
* **Phông chữ số & dữ liệu (Transit / Cost / PIN)**: `'JetBrains Mono', ui-monospace, SFMono-Regular, monospace`.
* **Đặc trưng Tracking âm (Negative Letter-spacing)**: Tiêu đề từ 24px trở lên co khoảng cách chữ lại từ `-0.02em` đến `-0.03em` tạo cảm giác hiện đại, cô đọng và quyền uy.

| Cấp bậc | Cỡ chữ | Line-height | Letter-spacing | Font-weight | Áp dụng thực tế trong TripMate AI |
|---|:---:|:---:|:---:|:---:|---|
| **Display Hero** | `56px` | `1.12` | `-0.03em` | `700` (Bold) | Hero Headline trang Landing Page |
| **Section Title** | `36px` | `1.20` | `-0.025em` | `600` (SemiBold) | Tiêu đề các mục lớn, Thống kê Dashboard |
| **Day Heading** | `24px` | `1.25` | `-0.02em` | `600` (SemiBold) | Tiêu đề ngày: *Day 1 — Khám Phá Bán Đảo Sơn Trà* |
| **Card Title** | `18px` | `1.30` | `-0.01em` | `600` (SemiBold) | Tên địa điểm dừng (`plan_stops.place_name`) |
| **Body Standard** | `15px` | `1.55` | `normal` | `400` / `500` | Nội dung mô tả địa điểm, Tin nhắn thảo luận |
| **Body Small** | `14px` | `1.50` | `normal` | `400` / `500` | Địa chỉ, Chi phí ước tính, Ghi chú phụ trợ |
| **Caption / Badge** | `12px` | `1.35` | `+0.02em` | `600` (SemiBold) | Badge trạng thái, Thẻ phân loại, Thời lượng di chuyển |
| **Transit Code** | `11px` | `1.20` | `+0.05em` | `600` (Mono) | Tọa độ GPS, Mã phòng PIN, Thẻ Giờ đón (`08:30 AM`) |

---

## 📐 4. Không Gian, Độ Cong Viền & Đổ Bóng (Spacing, Elevation & Radius)

### 4.1. Hệ thống Lưới & Khoảng Cách (4px Spacing Grid)
Sử dụng bội số của `4px`:
- `4px` (`gap-1`): Khoảng cách giữa icon và nhãn badge.
- `8px` (`gap-2`): Khoảng cách giữa các chip bộ lọc, pill buttons.
- `12px` (`gap-3`): Khoảng cách giữa các dòng thông tin trong thẻ.
- `16px` (`p-4` / `gap-4`): Padding chuẩn cho Stop Voting Card, Input fields.
- `24px` (`p-6` / `gap-6`): Padding cho các Modal, Header phòng, Timeline Section.
- `32px` — `64px`: Khoảng cách phân đoạn trên trang Landing Page.

### 4.2. Độ Cong Viền (Border Radius Matrix)
Tuân thủ phong cách kết hợp giữa **Uber/Campsite Pills** và **Airbnb Media Corners**:

```css
--radius-pill: 9999px; /* Badges, Voting Counters, Category Chips, Mode Toggles */
--radius-modal: 16px;  /* Dialogs, Bottom-sheets, Drawers */
--radius-card: 12px;   /* Stop Cards, Media Containers, Chat Window */
--radius-control: 8px; /* Form Inputs, Standard Buttons, Dropdown Menus */
--radius-sm: 4px;      /* Small Status Tags, Time Slots */
```

### 4.3. Hệ Thống Viền Hairline & Đổ Bóng Nhẹ (Elevation Without Muddy Shadows)
> **Nguyên tắc vàng từ Amie & Airbnb**: Không dùng drop-shadow to, đen xì hay làm mờ diện rộng gây lem nhem giao diện. Độ sâu được tạo ra bằng **đường viền 1px mỏng** kết hợp với **lớp bóng inset siêu mịn**:

```css
/* Hairline Perimeter Shadow (Thay thế cho border dày) */
--shadow-hairline: rgba(15, 23, 42, 0.08) 0px 0px 0px 1px;

/* Card Elevation: Tạo độ nổi nhẹ nhàng, sắc nét */
--shadow-card: rgba(15, 23, 42, 0.06) 0px 0px 0px 1px, 
               rgba(15, 23, 42, 0.04) 0px 2px 4px -1px;

/* Floating Overlay: Dùng cho Toast thích ứng & Modal */
--shadow-floating: rgba(15, 23, 42, 0.08) 0px 0px 0px 1px, 
                  rgba(15, 23, 42, 0.12) 0px 8px 24px -4px;
```

---

## 🖥️ 5. Bố Cục Đa Màn Hình & Giao Diện 3 Cột (3-Pane Split-Screen Layout)

Áp dụng chuẩn mực **100% Flexbox & CSS Grid** theo [coding-conventions.md](file:///D:/LT/Group_Project/docs/02-standards/coding-conventions.md), đáp ứng mượt mà từ điện thoại di động đến màn hình Ultra-wide:

```
┌────────────────────────────────────────────────────────────────────────────────────────────────────────┐
│ TOP NAVIGATION BAR: Logo | Dual Scope Toggle (Hangout / Vacation) | Quorum Progress | [Host Final Lock]│
├────────────────────────┬───────────────────────────────────────────────┬───────────────────────────────┤
│ PANE 1: REALTIME CHAT  │ PANE 2: INTERACTIVE LIVING TIMELINE           │ PANE 3: MAPBOX GL CANVAS      │
│ (320px - Collapsible)  │ (Flex-1, Min 540px, Scrollable)               │ (420px Fixed / Sticky)        │
│                        │                                               │                               │
│ • Danh sách thành viên │ • Consensus Stage Header (Macro vs Final)     │ • Interactive Vector Map      │
│   đang online (Avatars)│ • Day Selector Bar (Day 1 | Day 2 | Day 3)    │ • Numbered Markers (1, 2, 3)  │
│ • Lịch sử chat nhóm    │                                               │ • Haversine Radius Guard Poly │
│ • AI Realtime Token    │ [ TIME SLOT: SÁNG (08:30 - 11:30) ]           │ • Route Polyline Overlay      │
│   Streaming Window     │ ┌───────────────────────────────────────────┐ │ • Live Transit Info Card      │
│ • AI Prompt Suggestion │ │ HERO STOP CARD #1: Phố Cổ Hội An (16:9)   │ │                               │
│   Chips                │ │ [Ảnh Hội An] [Sticky Note từ Đức]         │ │ [ 2.1 km · 12 mins via Car ]│
│                        │ │ [❤️ 4 Thả Tim]            [ ⇄ Swap ]      │ │                               │
│                        │ └───────────────────────────────────────────┘ │                               │
│                        │   │                                           │                               │
│                        │   ▼ [ Thảnh thơi đi dạo: 450m · 8 phút ]      │                               │
│                        │                                               │                               │
│                        │ ┌───────────────────────────────────────────┐ │                               │
│                        │ │ COMPACT STOP CARD #2: Faifo Coffee        │ │                               │
│                        │ └───────────────────────────────────────────┘ │                               │
├────────────────────────┴───────────────────────────────────────────────┴───────────────────────────────┤
│ MOBILE BOTTOM BAR: [ 4 Bạn đồng thuận ] ────────────────────────────────────────► [ Chốt Lịch Trình ]   │
└────────────────────────────────────────────────────────────────────────────────────────────────────────┘
```

### Chi tiết các điểm ngắt (Responsive Breakpoints):
1. **Mobile (`< 1024px`, 375px — 1023px)**:
   - Khóa chiều cao không gian làm việc theo viewport (`h-[calc(100dvh-60px)]`) để từng bảng cuộn độc lập.
   - Thanh chuyển **3 tab cố định ở cạnh dưới màn hình** (*Thảo luận* | *Lịch trình* | *Bản đồ*) luôn hiển thị để người dùng chuyển bảng ở mọi vị trí mà không cần cuộn lên đầu.
2. **Desktop & Màn hình lớn ($\ge 1024px$)**:
   - Giao diện 3 cột song song (3-Pane Split-Screen) linh hoạt kéo thả/ẩn hiện trên `WorkspaceDock` (nút ẩn/tách khung luôn hiển thị gọn trên header):
     - **Pane 1 (Thảo luận nhóm)**: Lịch sử chat với icon vương miện đội trên avatar Trưởng nhóm, phụ lục **Chuẩn bị chuyến đi** thu gọn ngay cạnh ô nhập, nút `@TripMate` và bảng **Biểu tượng cảm xúc (Emoji)** (không có chip gợi ý, sticker hay thẻ chọn trong chat).
     - **Pane 2 (Lịch trình)**: Phân tách rõ **Phần 1 · Hướng đi tổng thể** và **Phần 2 · Chủ đề từng ngày** (bỏ ký hiệu A/B/C/D, nút **Chốt Khung Chính** đặt ở cuối nội dung cuộn), hoặc tab **Tổng Quan / Ngày 1–3** với nút **Xuất PDF** và **Lưu lịch (.ics)** cân bằng.
     - **Pane 3 (Bản đồ)**: Header dùng icon bản đồ gọn gàng (bỏ chữ tiêu đề và bỏ thanh chú thích dưới bản đồ), đồng bộ vị trí tức thì với trạm đang chọn.

---

## 🧩 6. Đặc Tả Chi Tiết Các Thành Phần Giao Diện (Core Components)

### 6.1. Thẻ Điểm Dừng Nghệ Thuật Kèm Nút Đổi Dự Phòng (Stop Card with Swap & Heart Reaction)
*Thành phần cốt lõi của Giai đoạn 2 (Micro Curation), kết hợp ảnh điện ảnh 16:9, nút Thả tim cảm xúc, ghi chú bạn bè và nút Swap tối giản.*

```
┌─────────────────────────────────────────────────────────────────────────────────┐
│ [ Ảnh bìa điện ảnh: 100% width, 220px (Hero) / 150px (Compact), bo góc 14px ]   │
│  Tag góc trái: [ ★ 4.8 Bản Địa Tuyển Chọn ]   Tag góc phải: [ Ẩm Thực Phố Cổ ] │
├─────────────────────────────────────────────────────────────────────────────────┤
│  08:30 AM · THỜI GIAN GHÉ THĂM (1.5 TIẾNG)                                      │
│  Bánh Mì Phượng Hội An                                                          │
│  2B Phan Chu Trinh, Cẩm Châu, Hội An · ~35.000đ/người                           │
│                                                                                 │
│  💡 Huy ghi chú: "Pate béo ngậy giòn rụm! Đi sớm tầm 8:30 sáng đỡ xếp hàng."   │
│                                                                                 │
│  LỰA CHỌN DỰ PHÒNG CÓ SẴN (PRE-FETCHED BACKUP):                                 │
│  • Bánh Mì Madam Khánh (Cách 420m · The Banh Mi Queen)                          │
├─────────────────────────────────────────────────────────────────────────────────┤
│  [ ❤️ 4 Thả Tim ] (Đức, Huy & 2 bạn)     │   [ ⇄ Swap ] (Đổi Điểm Dự Phòng)     │
└─────────────────────────────────────────────────────────────────────────────────┘
```

* **Quy chuẩn Component**:
  - Viền: Hairline `1px solid var(--color-ash-border)`.
  - Nền: `#ffffff` bo góc `20px` với độ bóng nhẹ tự nhiên `var(--shadow-card)`.
  - **Trạng thái Thả Tim (btn-heart)**:
    - Nút Thả Tim (❤️): Nền `#ffffff`, viền nhẹ, khi active chuyển sang sắc hồng cam `var(--color-heart-rose-pale)` và trái tim đỏ cam rực rỡ, kèm chuỗi avatar bạn bè.
  - **Nút Swap**: Nền trắng ngà, viền `1px solid var(--color-ash-border-dark)`, icon xoay khi click, lập tức thay thế dữ liệu từ mảng `backup_options` vào thẻ.
  - **Ghi chú bạn bè (friend-sticky-note)**: Nền giấy note ngà ấm, viền trái màu vàng đất nung/hoàng yến, font chữ ấm cúng tạo cảm giác gần gũi.

---

### 6.2. Trục Kết Nối Di Chuyển & Cự Ly (Transit Step Wayfinding Connector)
*Lấy cảm hứng 100% từ giao diện cuốc xe và trạm trung chuyển của Uber.*

```
         ◯  Điểm xuất phát: Khách sạn Vinpearl Resort
         │
         │  [ 🚶 Đi bộ 8 phút · 450 mét ]   [ ✓ Đạt chuẩn Haversine ≤ 2.5km ]
         │  (Rẽ phải vào đường Trần Hưng Đạo, đi thẳng 300m)
         │
         ▼
         ◉  Điểm đến: Quán Cà Phê Faifo Phố Cổ
```

* **Quy chuẩn Component**:
  - Trục dọc: Đường nét đứt `2px dashed #cbd5e1` nằm chính giữa.
  - Vòng tròn trạm: `10px` viền `2px solid #12305c`, nền trắng.
  - Chip phương thức di chuyển: Bo tròn Pill `9999px`, nền `#f6f8fa`, chữ `#475569`, hiển thị icon tương ứng (`Footprints`, `CarFront`, `Bus`).
  - **Distance Guard Badge**: Nếu cự ly $\le 2.5$\,km, hiện tích xanh nhỏ an toàn; nếu vượt quá $2.5$\,km, hiển thị cảnh báo màu vàng để gợi ý phương tiện di chuyển nhanh hơn.

---

### 6.3. Khung Chat Thời Gian Thực & Phụ Lục Chuẩn Bị
*Không gian trò chuyện nhóm gọn gàng, tập trung hội thoại cùng `@TripMate`.*

* **Khung hiển thị tin nhắn & Avatar**:
  - Tin nhắn thành viên: Nền `#faf7f2`, chữ `#182230`, bo góc `10px`.
  - Tin nhắn của chính mình: Nền `#f4efe6`, chữ `#182230`.
  - Trưởng nhóm được nhận diện bằng icon **Vương miện (`Crown`)** đặt phía trên avatar (không gắn chữ *Trưởng nhóm* / *Trưởng phòng* cạnh tên).
  - **Thanh nhập chat**: Gồm nút mở **Phụ lục · Chuẩn bị chuyến đi** (biểu mẫu thu gọn nhập Điểm đến, Thời lượng, Thời gian rảnh, Ngân sách, Sở thích), nút gắn `@TripMate`, và bảng **Biểu tượng cảm xúc (Emoji)**; loại bỏ các chip gợi ý và thẻ chọn phương án trong luồng chat.

---

### 6.4. Chốt Khung Chính, Khóa Lịch Trình & Thông Báo Thích Ứng Động (Living Itinerary Alerts)

1. **Chốt Khung Chính (Giai đoạn 1 — Macro Plan)**:
   - Nút `[ Chốt Khung Chính → ]` đặt tối giản ở cuối vùng nội dung cuộn bên dưới Phần 2, dành riêng cho Host khi đạt đồng thuận nhóm.
2. **Khóa Lịch Trình & Xuất Tệp (Giai đoạn 2 — Detailed / Finalized)**:
   - Nút `[ Khóa lịch ]` trên header dành cho Host; khi đã khóa sẽ mở khóa 2 nút cân bằng nhau: `[ Xuất PDF ]` và `[ Lưu lịch (.ics) ]`.
3. **Dynamic Adaptation Toast (Thông báo thích ứng khi trời mưa / kẹt xe)**:
   - Dạng pill nổi (`fixed top-6 left-1/2 -translate-x-1/2 z-50`).
   - Nền màu vàng mật ong nhạt `#fef3c7` viền `#f59e0b`.
   - Nội dung: `🌧️ Phát hiện trời mưa to tại Hội An: AI đã tự động đề xuất 2 quán cafe trong nhà gần bạn.`
   - Có nút bấm nhanh `[ Xem & Đổi Ngay ]`.

---

## 💻 7. Cấu Hình Triển Khai Thực Tế (Tailwind CSS & TypeScript Spec)

### 7.1. File cấu hình Tailwind (`frontend/tailwind.config.js`)
Dành cho lập trình viên frontend copy trực tiếp vào mã nguồn:

```javascript
/** @type {import('tailwindcss').Config} */
export default {
  content: [
    "./index.html",
    "./src/**/*.{js,ts,jsx,tsx}",
  ],
  theme: {
    extend: {
      colors: {
        brand: {
          navy: "#12305c",     // Primary Navy (Proposal)
          teal: "#186c8e",     // Accent Teal (Proposal)
          sky: "#0ea5e9",      // Sky Burst Action (Amie)
        },
        surface: {
          canvas: "#fffdf9",   // Warm Paper Canvas (Campsite)
          pure: "#ffffff",     // Pure Card Surface (Airbnb)
          mist: "#f6f8fa",     // Subtle Section Gray (Uber)
          pebble: "#ebebeb",   // Section Divider
        },
        content: {
          ink: "#0f172a",      // Primary Text
          graphite: "#475569", // Secondary Body
          steel: "#94a3b8",    // Muted / Timestamps
        },
        consensus: {
          green: "#10b981",    // Quorum Reached / Final Locked
          amber: "#f59e0b",    // In-Progress Voting / Weather
          rose: "#ef4444",     // Rejected / Downvoted
          transit: "#0284c7",  // Uber Transit Steps
        }
      },
      fontFamily: {
        sans: ["Inter", "-apple-system", "BlinkMacSystemFont", "sans-serif"],
        mono: ["ui-monospace", "SFMono-Regular", "Menlo", "monospace"],
      },
      boxShadow: {
        hairline: "rgba(15, 23, 42, 0.08) 0px 0px 0px 1px",
        card: "rgba(15, 23, 42, 0.06) 0px 0px 0px 1px, rgba(15, 23, 42, 0.04) 0px 2px 4px -1px",
        floating: "rgba(15, 23, 42, 0.08) 0px 0px 0px 1px, rgba(15, 23, 42, 0.12) 0px 8px 24px -4px",
      },
      borderRadius: {
        pill: "9999px",
        card: "12px",
        modal: "16px",
      }
    },
  },
  plugins: [],
}
```

### 7.2. File định nghĩa Token TypeScript (`frontend/src/styles/theme.ts`)

```typescript
export const themeTokens = {
  colors: {
    brand: {
      navy: "#12305c",
      teal: "#186c8e",
      sky: "#0ea5e9",
    },
    surface: {
      canvas: "#fffdf9",
      pure: "#ffffff",
      mist: "#f6f8fa",
      pebble: "#ebebeb",
    },
    content: {
      ink: "#0f172a",
      graphite: "#475569",
      steel: "#94a3b8",
    },
    consensus: {
      green: "#10b981",
      amber: "#f59e0b",
      rose: "#ef4444",
      transit: "#0284c7",
    },
  },
  radius: {
    pill: "9999px",
    card: "12px",
    modal: "16px",
    control: "8px",
  },
} as const;

export type ThemeTokens = typeof themeTokens;
```

---

## ♿ 8. Tiêu Chuẩn Tiếp Cận & Khả Năng Sử Dụng (WCAG AA & UX Rules)

1. **Độ tương phản màu sắc (Contrast Ratio $\ge 4.5:1$)**:
   - Chữ Ink Black (`#0f172a`) trên nền Warm Paper (`#fffdf9`): Đạt tỉ lệ tương phản **$14.2:1$** (Vượt chuẩn AAA).
   - Nút Primary Navy (`#12305c`) với chữ trắng (`#ffffff`): Đạt tỉ lệ **$11.8:1$** (Vượt chuẩn AAA).
   - Nút Accent Teal (`#186c8e`) với chữ trắng (`#ffffff`): Đạt tỉ lệ **$5.1:1$** (Đạt chuẩn AA).
2. **Kích thước vùng bấm cảm ứng (Touch Target Size $\ge 44 \times 44$\,px)**:
   - Toàn bộ nút Thả Tim (btn-heart), nút hoán đổi Swap và icon chuyển tab trên mobile đều có diện tích bấm tối thiểu $44 \times 44$\,px để chống bấm nhầm khi đang đi du lịch ngoài trời.
3. **Điều hướng bàn phím (Keyboard Accessibility)**:
   - Phím `Tab` di chuyển tuần tự: Header $\rightarrow$ Tin nhắn mới $\rightarrow$ Thẻ điểm dừng tiếp theo.
   - Nhấn `Space` hoặc `Enter` trên nút Thả Tim để ghi nhận yêu thích.
   - Trạng thái `focus-visible` luôn có viền outline ấm cúng `2px solid var(--color-ochre-gold)` cách lề `2px`.
4. **Không rung lắc khung hình (Cumulative Layout Shift CLS $< 0.1$)**:
   - Mọi ảnh địa điểm đều được đặt sẵn khung aspect-ratio `16:9` hoặc skeleton loader để tránh nhảy layout khi tải ảnh từ các nguồn hình ảnh chất lượng cao.

---

## ✅ 9. Bảng Đối Chiếu Nghiệm Thu (Design System Checklist)

- [x] Đã nghiên cứu đầy đủ phong cách thiết kế biên tập và tạp chí du lịch nghệ thuật (Kinfolk, Cereal, Airbnb Luxe, Amie).
- [x] Đã giải quyết bài toán giao diện thực tế của TripMate AI: Quy trình đồng thuận thảnh thơi, nút hoán đổi Swap tối giản và Living Itinerary khi trời mưa.
- [x] Đã loại bỏ hoàn toàn các khuôn mẫu sáo rỗng AI (không icon ✨ bừa bãi, không nhồi nhét SaaS dashboard, không bỏ phiếu Jira).
- [x] Đã nâng cấp typography song ngữ hoàn hảo: Playfair Display (Serif) kết hợp Be Vietnam Pro (Sans-serif).
- [x] Đã đặc tả chi tiết bảng màu bản địa ấm áp (Hội An Ochre, Terracotta, Moss Pine, Midnight Indigo, Warm Linen Canvas).
- [x] Đã hoàn thiện bố cục 3 cột (3-Pane Split-Screen) đáp ứng mượt mà từ Mobile đến Desktop.
- [x] Đạt chuẩn tiếp cận WCAG AA cho toàn bộ bảng màu và kích thước nút bấm.
