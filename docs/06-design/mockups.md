# 🎨 Hi-Fi Mockups, Thư Viện Component & Chuẩn WCAG AA (TASK-011)
## Dự án: TripMate AI — Đồng bộ với `design/fe_demo` & `frontend/src/components/ui/`

---

## 1. Interactive Hi-Fi Prototype (`design/fe_demo`)

Bản mẫu Hi-Fi đầy đủ luồng tương tác đã được dựng và kiểm chứng tại [`design/fe_demo/`](../../design/fe_demo/README.md):
- **Landing Page & Auth**: Hero showcase, 16 điểm đến Wikimedia Commons, modal Đăng ký / Đăng nhập (`AuthModal.tsx`).
- **3-Pane Split Workspace (`WorkspaceDock`)**: Thảo luận nhóm (`ChatPanel.tsx` + Phụ lục Chuẩn bị + Emoji + Vương miện Trưởng nhóm) — Chủ đề & Hướng đi / Chi tiết ngày (`TimelinePanel.tsx`) — Bản đồ (`MapPanel.tsx`).
- **Mở rộng**: Nhật ký chuyến đi (`MemoriesView.tsx`), Checklist (`ChecklistView.tsx`), Bạn bè (`FriendsView.tsx`), Hồ sơ & Avatar (`ProfileSettingsView.tsx`), Thanh chuyển 3 tab cố định trên Mobile (`< 1024px`).

---

## 2. Thư Viện Component Chuẩn (`frontend/src/components/ui/`)

| Component | File | Variants / Props chính | Mục đích |
|---|---|---|---|
| `Button` | `frontend/src/components/ui/Button.tsx` | `variant`: `primary \| secondary \| ghost \| danger`; `size`: `sm \| md \| lg` | Nút hành động chuẩn với focus ring `#d99726` |
| `Card` | `frontend/src/components/ui/Card.tsx` | `tone`: `pure \| nested \| sand` | Phân cấp 3 tầng nền giấy ấm (`#ffffff`, `#faf7f2`, `#f4efe6`) |
| `Modal` | `frontend/src/components/ui/Modal.tsx` | `open`, `title`, `onClose`, `maxWidthClass` | Hộp thoại chuẩn `role="dialog"`, đóng bằng `Escape` |
| `ProgressBar` | `frontend/src/components/ui/ProgressBar.tsx` | `value`, `max`, `tone`: `navy \| moss \| ochre` | Thanh tiến trình chuẩn `role="progressbar"` |

---

## 3. Kiểm Tra Tương Phản WCAG AA & Responsive

- **Ink Black (`#182230`) trên Pure White (`#ffffff`)**: ~`15.8:1` (Đạt AAA).
- **Ink Black (`#182230`) trên Warm Sand (`#f4efe6`)**: ~`13.7:1` (Đạt AAA).
- **Primary Navy (`#12305c`) với chữ trắng (`#ffffff`)**: ~`12.9:1` (Đạt AAA).
- **Moss (`#264e41`) với chữ trắng (`#ffffff`)**: ~`9.4:1` (Đạt AAA).
- **Focus Visible**: Viền `2px solid #d99726` (`outline-offset: 2px`) trên toàn bộ nút và điều khiển.
- **Mobile Touch Target**: Thanh chuyển 3 tab cố định đáy màn hình và các nút hành động chính đảm bảo dễ bấm trên màn hình `375px+`.
