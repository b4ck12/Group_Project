# Media, Logo & Diagram Manifest — TripMate AI Report

Danh mục đầy đủ toàn bộ **Logo**, **Sơ đồ (Diagrams)**, **Biểu đồ (Charts)** và **Ảnh chụp giao diện (Screenshots)** gắn với từng chương trong khung `report/main.tex`.

## 1. Logo
| Vị trí | File / Đường dẫn | Trạng thái | Ghi chú |
|---|---|---|---|
| Trang bìa (`00-cover.tex`) | `report/usth_logo.png` | **Đã có sẵn** | Logo chính thức của USTH, căn giữa đầu trang bìa |
| Trang bìa (`00-cover.tex`, tùy chọn) | `report/figures/tripmate-logo.png` | Tùy chọn (export từ `frontend/public/favicon.svg`) | Biểu tượng sản phẩm TripMate AI nếu muốn đặt gọn cạnh tiêu đề |
| Chương 2 (`sec:tech-stack`) | `report/figures/fig-2-3-tech-stack-layers.png` | Cần vẽ | Sơ đồ tầng công nghệ kèm logo React, Vite, Leaflet, FastAPI, Supabase/PostgreSQL, Upstash/Redis, DeepSeek, OSRM, Vercel, Render |

## 2. Sơ đồ kỹ thuật (Diagrams)
| Vị trí | Label | File / Đường dẫn | Trạng thái | Nội dung sơ đồ cần thể hiện |
|---|---|---|---|---|
| Ch. 1 — `1.1` | `fig:problem-vs-tripmate` | `report/figures/fig-1-1-problem-vs-tripmate.png` | Cần vẽ | So sánh trực quan: lập lịch thủ công phân mảnh (Zalo, Maps, Notes, TripAdvisor) vs. phòng cộng tác hợp nhất TripMate AI |
| Ch. 1 — `1.5` | `fig:contract-first-workflow` | `report/figures/fig-1-2-contract-first-workflow.png` | Cần vẽ | Quy trình làm việc song song 6 thành viên dựa trên Contract-First OpenAPI + MSW + AI Fixtures |
| Ch. 2 — `2.2` | `fig:react-to-toolcalling` | `backend/app/ai_agents/diagrams/Evolutionfromtext-basedReActtotool-callingReAct.png` | **Đã có sẵn** | Tiến hóa từ ReAct dạng text sang Tool-Calling ReAct có cấu trúc |
| Ch. 2 — `2.2` | `fig:openai-toolcalling` | `backend/app/ai_agents/diagrams/openio_toolcalling.png` | **Đã có sẵn** | Vòng lặp gọi tool chuẩn OpenAI SDK (`AsyncOpenAI`) |
| Ch. 3 — `3.3` | `fig:usecase-overall` | `diag/USECASE.png` (gốc: `diag/Usecaseoverall.mdj`) | **Đã có sẵn** | Sơ đồ Use Case tổng quát toàn hệ thống (Guest, Member, Host, System Admin, AI Agent) |
| Ch. 3 — `3.4` | `fig:activity-consensus` | `report/figures/fig-3-2-activity-consensus.png` | Cần vẽ | Activity Diagram cho quy trình Two-Stage Consensus (Prep -> Macro Lock -> Micro Voting -> Final Lock -> Living Itinerary) |
| Ch. 4 — `4.1` | `fig:cloud-architecture` | `report/figures/fig-4-1-cloud-architecture.png` | Cần vẽ | Kiến trúc triển khai Multi-Cloud (Vercel SPA, Render Gateway & Worker, Supabase Postgres + Supavisor, Upstash Redis, External APIs) |
| Ch. 4 — `4.2` | `fig:erd` | `report/figures/fig-4-2-erd.png` | Cần vẽ | Sơ đồ ERD chuẩn hóa 2 schema (`core` 16 bảng + `checkpoints` 1 bảng = 17 bảng) |
| Ch. 4 — `4.3` | `fig:seq-realtime-chat` | `diag/REALTIME CHAT.png` | **Đã có sẵn** | Sequence Diagram luồng Chat Realtime, Gateway Input Filter, Redis Streams và WebSocket fan-out |
| Ch. 4 — `4.3` | `fig:seq-auth-room-join` | `report/figures/fig-4-4-seq-auth-room-join.png` | Cần vẽ | Sequence Diagram xác thực JWT/OTP/OAuth2 và chính sách vào phòng (`APPROVAL_REQUIRED` / `FRIENDS_AUTO` / `INSTANT`) |
| Ch. 4 — `4.4` | `fig:consensus-grounding` | `diag/Two-Stage Consensus & Grounding.png` | **Đã có sẵn** | Sơ đồ máy trạng thái 2 pha (Macro/Micro) và Four-Tier Grounding Pipeline |
| Ch. 4 — `4.4` | `fig:agent-context-design` | `backend/app/ai_agents/diagrams/THEEXECUTIONCONTEXT-CENTEREDDESIGN.png` | **Đã có sẵn** | Kiến trúc Execution-Context-Centered và lưu vết `AgentCheckpoint` |
| Ch. 4 — `4.4` | `fig:seq-micro-curation` | `report/figures/fig-4-7-seq-micro-curation.png` | Cần vẽ | Sequence Diagram Phase 2 progressive per-stop curation (GG_Place/Places/OSM -> OSRM/+07:00 time/category guard -> DB -> WS) |
| Ch. 4 — `4.5` | `fig:workspace-wireframe` | `report/figures/fig-4-8-workspace-wireframe.png` | Cần vẽ | Bố cục 3-Pane Workspace trên Desktop (`ChatPanel` — `Prep/TimelinePanel` — `MapPanel`) và 3 tab trên Mobile |
| Ch. 5 — `5.1` | `fig:module-dependency` | `report/figures/fig-5-1-module-dependency.png` | Cần vẽ | Sơ đồ phân tầng Clean Architecture (Backend), `GG_Place` adapter & Feature-Sliced Design (Frontend) |
| Ch. 5 — `5.3` | `fig:agent-five-methods` | `backend/app/ai_agents/diagrams/FiveCoreMethodAgentImplementation.png` | **Đã có sẵn** | 5 phương thức cốt lõi hiện thực hóa AI Agent Worker |
| Ch. 5 — `5.4` | `fig:living-itinerary-versioning` | `report/figures/fig-5-3-living-itinerary-versioning.png` | Cần vẽ | Cơ chế quản lý phiên bản không ghi đè (`v1 -> v2 -> v3`) qua `core.plans.parent_plan_id` và `replaced_by_stop_id` |

## 3. Ảnh chụp giao diện & Biểu đồ đánh giá (Screenshots & Plots — Chương 6)
| Vị trí | Label | File / Đường dẫn | Trạng thái | Nội dung cần chụp / xuất |
|---|---|---|---|---|
| Ch. 6 — `6.3` | `fig:case-study-route` | `report/figures/fig-6-1-case-study-route.png` | Cần chụp | Bản đồ Leaflet của kịch bản Case Study hoàn chỉnh (các trạm gom cụm + tuyến OSRM) |
| Ch. 6 — `6.4` | `fig:locust-benchmark` | `report/figures/fig-6-2-locust-benchmark.png` | Cần xuất | Biểu đồ độ trễ p50/p95 và throughput từ Locust load test |
| Ch. 6 — `6.5` | `fig:ui-landing-auth` | `report/figures/fig-6-3-ui-landing-auth.png` | Cần chụp | Landing Page, thanh lập kế hoạch nhanh và màn hình Đăng nhập/OTP/OAuth2 |
| Ch. 6 — `6.5` | `fig:ui-workspace-macro` | `report/figures/fig-6-4-ui-workspace-macro.png` | Cần chụp | Workspace 3 cột ở Giai đoạn 1 (Chat `@TripMate` + Prep Form / Macro Options + Bản đồ) |
| Ch. 6 — `6.5` | `fig:ui-workspace-micro` | `report/figures/fig-6-5-ui-workspace-micro.png` | Cần chụp | Giai đoạn 2 Micro Curation (thẻ bình chọn điểm dừng, progressive unlock, rổ dự phòng 1-Click Swap) |
| Ch. 6 — `6.5` | `fig:ui-export-pdf-history` | `report/figures/fig-6-6-ui-export-pdf-history.png` | Cần chụp | Xuất PDF tiếng Việt (`fpdf2`) / file `.ics` và modal Lịch sử phiên bản (`v1 -> v2 -> v3`) |
| Ch. 6 — `6.5` | `fig:ui-social-memories` | `report/figures/fig-6-7-ui-social-memories.png` | Cần chụp | Tìm bạn kiểu Facebook, Hồ sơ công khai, Checklist hành lý và Nhật ký chuyến đi (Trip Memories) |
| Ch. 6 — `6.5` | `fig:ui-admin-telemetry` | `report/figures/fig-6-8-ui-admin-telemetry.png` | Cần chụp | Quản trị 2 cấp: Room Admin (chính sách vào phòng & duyệt yêu cầu) và System Admin (token/latency `agent_logs`) |
| Ch. 6 — `6.6` | `fig:cicd-pipeline` | `report/figures/fig-6-9-cicd-pipeline.png` | Cần chụp | Trạng thái GitHub Actions CI/CD xanh và các dịch vụ chạy trên Vercel / Render |
