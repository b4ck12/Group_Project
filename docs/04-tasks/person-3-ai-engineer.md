# 👤 Person 3 — Nguyễn Tùng Dương & Tạ Quang Huy (AI Agent Team: OpenAI SDK & DeepSeek-V4)

> **Người phụ trách**: 
> - **Nguyễn Tùng Dương** (AI Agent Lead: Unified Agent Architecture, Two-Phase State Machine, Model Abstraction Layer, Four-Tier Grounding Pipeline, Haversine Geo-Clustering)
> - **Tạ Quang Huy** (AI Integration Bridge: Data Access Layer DAL, Typed Checkpointing Bridge & Tool Calling)  
> **Sở hữu**: Toàn bộ hệ thống AI Agent trên nền tảng Python AsyncIO + OpenAI Python SDK (`AsyncOpenAI`) và mô hình DeepSeek-V4 (theo [ADR-001](../03-architecture/adr/ADR-001-pure-openai-sdk-agent.md)). Chạy song song từ Sprint 1 bằng **mock fixtures JSON**, không phụ thuộc vào tiến độ database thật.  
> **Quy định tracking bắt buộc**: Sau khi hoàn thành code và test mỗi task, đổi `[ ]` thành `[x]` kèm link PR, ngày hoàn thành và cập nhật tài liệu kỹ thuật tương ứng theo [post-task-documentation.md](../01-workflow/post-task-documentation.md).
> **Đồng bộ hành vi với `design/fe_demo`**: Agent đọc đồng thời ngữ cảnh Chat và trạng thái Bảng giữa (`planStage`, `prepState`, `proposals`, `activeDayTab`, `activeStopId`), nhận biểu mẫu **Phụ lục · Chuẩn bị chuyến đi** gửi từ khung Chat, tự gợi ý điểm đến khi để trống, tính ngày giờ phù hợp từ lịch rảnh, xử lý vé máy bay/lưu ý trong chat và xem xét góp ý/đề xuất cho cả Macro Plan (hướng đi, chủ đề ngày) lẫn từng trạm PlanStop.

---

## 📊 Progress Tracker

| Sprint | Số Tasks | Phụ trách | Đã hoàn thành | Trạng thái |
|:---:|:---:|:---:|:---:|:---:|
| **Sprint 0** | 1 Task | Nguyễn Tùng Dương & Tạ Quang Huy | 1/1 | ✅ Done |
| **Sprint 1** | 2 Tasks | Nguyễn Tùng Dương | 2/2 | ✅ Done |
| **Sprint 2** | 3 Tasks | Nguyễn Tùng Dương | 3/3 | ✅ Done |
| **Sprint 3** | 3 Tasks | Nguyễn Tùng Dương & Tạ Quang Huy | 3/3 | ✅ Done |
| **Sprint 4** | 2 Tasks | Nguyễn Tùng Dương & Tạ Quang Huy | 2/2 | ✅ Done |
| **Tổng cộng** | **11 Tasks** | 2 Thành viên | 11/11 | ✅ Done |

---

## 🛠️ Detailed Sprint Backlog

### Sprint 0 — State Schema & Fixture Data Definition
- [x] **`TASK-003`** `[AI - Nguyễn Tùng Dương & Tạ Quang Huy]` **Agent State Schema & Fixture Data Definition**
  - **Feature**: #17
  - **Target Files**: `backend/app/ai_agents/state.py`, `backend/app/ai_agents/fixtures/` (`mock_places.json`, `mock_roadmaps.json`)
  - **Acceptance Criteria**: Định nghĩa Pydantic `AgentState` chứa `phase`, `macro_locked`, `final_locked`, `budget_tier`, `transit_info` (vé máy bay/tàu liên tỉnh khứ hồi), `budget_breakdown` (bóc tách vé máy bay và Land Budget 5 nhóm phí), `running_cost`, `daily_themes`, `plan_stops` (gồm `price_level`, `estimated_cost`, `cost_per_person`), `backup_options`. Dữ liệu mock fixtures validate pass 100% với DB models.
  - **Docs & Tracking**: Cập nhật `docs/03-architecture/ai-agent-architecture.md` + tick `[x]`.

### Sprint 1 — Two-Phase State Machine & Model Abstraction Layer
- [x] **`TASK-109`** `[AI - Nguyễn Tùng Dương]` **Two-Phase State Machine Skeleton (Pure OpenAI SDK)** *(Branch: `feature/TASK-109-state-machine` - 28/11/2026)*
  - **Feature**: #17
  - **Target Files**: `backend/app/ai_agents/state_machine.py`, `backend/app/ai_agents/tools.py`
  - **Acceptance Criteria**: Xây dựng máy trạng thái 2 pha thuần Python AsyncIO + OpenAI SDK (`AsyncOpenAI`) gồm Phase 1 Macro State và Phase 2 Micro State, kiểm soát chuyển pha dựa trên cờ `macro_locked`, giới hạn tối đa `AI_MAX_STEPS_PER_SESSION = 15` bước.
  - **Docs & Tracking**: Cập nhật `ai-agent-architecture.md` + tick `[x]`.
- [x] **`TASK-110`** `[AI - Nguyễn Tùng Dương]` **DeepSeek-V4 Provider & Model Abstraction Layer** *(Branch: `feature/TASK-110-model-abstraction` - 28/11/2026)*
  - **Feature**: #18
  - **Target Files**: `backend/app/ai_agents/model_abstraction.py`
  - **Acceptance Criteria**: Dùng client `openai.AsyncOpenAI` gọi mô hình chính `deepseek-v4` (`base_url=https://api.deepseek.com/v1`), tích hợp cơ chế tự động fallback trong suốt sang OpenAI GPT-4o hoặc Google Gemini OpenAI-compatible endpoint qua hoán đổi `base_url` khi DeepSeek gặp lỗi.
  - **Docs & Tracking**: Cập nhật `ai-agent-architecture.md` + tick `[x]`.

### Sprint 2 — Phase 1 Macro State & Four-Tier Grounding Setup
- [x] **`TASK-209`** `[AI - Nguyễn Tùng Dương]` **Tier 1: Pydantic Schema Enforcement for Macro Drafting** *(Branch: `feature/TASK-209-macro-planner` - 30/11/2026)*
  - **Feature**: #19
  - **Target Files**: `backend/app/ai_agents/schemas.py`, `backend/app/ai_agents/nodes/macro_planner.py`
  - **Acceptance Criteria**: Soạn thảo số ngày, chủ đề từng ngày và ma trận phân bổ ngân sách vĩ mô (bóc tách vé máy bay 25-35% và Land Budget: Lưu trú 30-35%, Ẩm thực 30-35%, Hoạt động 15-20%, Di chuyển nội địa & Sân bay 8-12%, Dự phòng 5-10%) mà KHÔNG gọi API ngoài. Ép đầu ra LLM vào schema Pydantic nghiêm ngặt, loại bỏ text tự do lan man.
  - **Docs & Tracking**: Cập nhật `ai-agent-architecture.md` + tick `[x]`.
- [x] **`TASK-210`** `[AI - Nguyễn Tùng Dương]` **Tier 2: Live Map Check Verification Service** *(Branch: `feature/TASK-210-map-verifier` - 04/12/2026)*
  - **Feature**: #20
  - **Target Files**: `backend/app/ai_agents/grounding/map_verifier.py`
  - **Acceptance Criteria**: Đối chiếu từng địa điểm với Google Places API và OSM, xác thực `place_id` và giờ mở cửa thật 100%.
  - **Docs & Tracking**: Cập nhật `ai-agent-architecture.md` + tick `[x]`.
- [x] **`TASK-211`** `[AI - Nguyễn Tùng Dương]` **Tier 3: Haversine Geo-Clustering Algorithm (Distance Guard)** *(Branch: `feature/TASK-211-geo-clustering` - 04/12/2026)*
  - **Feature**: #21
  - **Target Files**: `backend/app/ai_agents/grounding/geo_clustering.py`
  - **Acceptance Criteria**: Gom cụm các điểm dừng trong cùng nửa ngày vào bán kính $\le 2.5$\,km ($\le 20$\,phút di chuyển) bằng công thức Haversine, loại bỏ lộ trình ziczac.
  - **Docs & Tracking**: Cập nhật `ai-agent-architecture.md` + tick `[x]`.

### Sprint 3 — Phase 2 Micro Curation State & Typed Checkpointing
- [x] **`TASK-308`** `[AI - Nguyễn Tùng Dương]` **Phase 2: Micro Curation State & Backup Stops Pre-fetching** *(Branch: `feature/TASK-308-micro-curator` - 20/12/2026)*
  - **Feature**: #22
  - **Target Files**: `backend/app/ai_agents/nodes/micro_curator.py`
  - **Acceptance Criteria**: Sau khi có Macro Lock, AI truy vấn Google Places/12Go Asia/Travel APIs qua PyBreaker, tự động tính cước đưa đón sân bay và cước Grab/xe máy theo Haversine, lọc quán theo phân khúc giá (`price_level`), áp dụng gom cụm 2--3 km, cơ chế cân đối bù trừ chi phí động (`running_cost <= total_budget`) và chuẩn bị sẵn 2 backup options cùng mức giá cho mỗi điểm dừng chính phục vụ 1-Click Swap.
  - **Docs & Tracking**: Cập nhật `ai-agent-architecture.md` + tick `[x]`.
- [x] **`TASK-309`** `[AI - Tạ Quang Huy]` **Typed State Persistence via SQLAlchemy Async DAL (JSONB Checkpoints)** *(Branch: `feature/TASK-309-typed-checkpoints-dal` - 20/12/2026)*
  - **Feature**: #23
  - **Target Files**: `backend/app/ai_agents/dal.py`
  - **Acceptance Criteria**: Lưu vết snapshot JSONB của `AgentState` vào bảng `checkpoints.agent_checkpoints` trên Supabase qua SQLAlchemy 2.0 Async DAL (tương thích Supavisor port 6543), hỗ trợ khôi phục phiên tự động khi container restart.
  - **Docs & Tracking**: Cập nhật `database-schema.md` + tick `[x]`.
- [x] **`TASK-310`** `[AI - Nguyễn Tùng Dương]` **Dynamic On-The-Go Adaptation Agent Node** *(Branch: `feature/TASK-310-adaptive-replanner` - 20/12/2026)*
  - **Feature**: #16
  - **Target Files**: `backend/app/ai_agents/nodes/adaptive_replanner.py`
  - **Acceptance Criteria**: Xử lý yêu cầu khẩn cấp trong chuyến đi (tìm quán cafe trong nhà gần vị trí hiện tại khi trời mưa), sinh thay đổi cho 1 stop duy nhất.
  - **Docs & Tracking**: Cập nhật `ai-agent-architecture.md` + tick `[x]`.

### Sprint 4 — Dynamic Adaptation & Grounding Benchmark
- [x] **`TASK-401`** `[AI - Nguyễn Tùng Dương]` **AI Agent Worker Consumer via Redis Streams** *(Branch: `feature/TASK-401-ai-worker-runtime` - 20/12/2026)*
  - **Feature**: #17
  - **Target Files**: `backend/app/worker.py`, `backend/app/api/v1/ai.py`
  - **Acceptance Criteria**: Background worker trên Render đọc task từ Redis Streams (`XREADGROUP`), chạy Two-Phase State Machine (OpenAI SDK) và bắn sự kiện qua Redis Pub/Sub. Bounded memory $\le 280$\,MB / $512$\,MB RAM.
  - **Docs & Tracking**: Cập nhật `system-architecture.md` + tick `[x]`.
- [x] **`TASK-413`** `[AI - Nguyễn Tùng Dương & Tạ Quang Huy]` **Grounding Benchmark Verification (100 Prompts Test)** *(Merged via PR #89)*
  - **Feature**: AI Evaluation
  - **Target Files**: `backend/tests/evaluation/grounding_benchmark.py`
  - **Acceptance Criteria**: Chạy script 100 prompts tự động qua Google Places API; đạt tỷ lệ xác thực $\ge 98\%$ và **0% địa điểm ảo**.
  - **Docs & Tracking**: Cập nhật `testing-guide.md` + tick `[x]`.
