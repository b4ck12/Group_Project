# MASTER REPORT OUTLINE & EDITORIAL BLUEPRINT — TRIPMATE AI

**Document**: USTH ICT Group Project Final Report (English, LaTeX)  
**Master LaTeX Entry**: `report/main.tex` (paired 1-to-1 with `report/chapters/*.tex`)  
**Style & Anti-AI Rules**: `report/style-sheet.md` | **Media Tracker**: `report/MEDIA_MANIFEST.md`  
**Target Length**: ~55–65 pages (aligned with USTH GP2526 Group 30, Group 49, and USTH Tourism Thesis benchmarks)  
**Codebase Baseline**: Branch `feat/curation-time-category-osrm-guards` (17 PostgreSQL tables across 2 schemas, 17 `/api/v1` routers + `/api/healthz`, 5 AI toolkits + Worker guarded write tools, `GG_Place` + OSRM + `fpdf2`, 92 backend test suites)

---

## 0. LINE OF ARGUMENT & TRACEABILITY MAP

Every chapter exists to advance one logical engineering argument:

| Stage | Chapter | Core Question Answered | Direct Link to Other Chapters |
|---|---|---|---|
| Problem | **Ch. 1 Introduction** | Why do small groups fail to plan trips smoothly, and what concrete targets does TripMate AI commit to? | Objectives (`1.3`) are verified in `Ch. 6` and answered in `7.1`. |
| Context | **Ch. 2 Background & Related Work** | Which architectural patterns, grounding methods, and existing tools justify our design choices? | Gaps in `2.4` motivate requirements in `Ch. 3` and architecture in `Ch. 4`. |
| Specification | **Ch. 3 System Analysis & Requirements** | What exact capabilities, roles, workflows, and measurable SLAs must the platform satisfy? | Functional/NFR targets (`3.1`–`3.2`) map 1-to-1 to tests in `6.2` & `6.4`. |
| Blueprint | **Ch. 4 System Architecture & Design** | How are cloud services, 17 DB tables, dual WebSockets, and the grounded AI agent engineered? | Every design block maps to concrete code in `Ch. 5`. |
| Realization | **Ch. 5 System Implementation** | How were the hard engineering parts built (OTP/OAuth2, InvitePolicy, Worker vs. SSE, OSRM, `fpdf2`)? | Implemented modules are exercised in `6.2`–`6.5`. |
| Proof | **Ch. 6 Testing, Evaluation & Deployment** | Does the system actually meet its functional, AI grounding, performance, and security targets? | Evidence here backs every claim in `Ch. 7`. |
| Synthesis | **Ch. 7 Conclusion & Future Work** | What was achieved, what remains limited, and what are the concrete next engineering steps? | Closes `1.3` Objectives and turns observed limits (`6.7`) into `7.2`. |

---

## FRONT MATTER (Unnumbered, Roman Numerals — ~5 pages)

| File | Section | Planned Content & Purpose | Visuals / Assets |
|---|---|---|---|
| `chapters/00-cover.tex` | Cover Page | Official USTH Department of ICT cover: report title, group number, supervisor, 6 students with IDs, Hanoi date. | `[LOGO \| READY]` `report/usth_logo.png` (top center); `[LOGO \| OPT]` `figures/tripmate-logo.png` |
| `chapters/00-acknowledgements.tex` | Acknowledgements | 2–3 short, natural paragraphs thanking supervisor, USTH ICT faculty, and user testers (no clichés). | None |
| `chapters/00-abstract.tex` | Abstract & Keywords | 200–250 words written last: problem -> Two-Stage Consensus + Unified Grounded AI Agent + real-time room -> key measured metrics from Ch. 6 -> 5–7 keywords. | None |
| `main.tex` | ToC / LoF / LoT | Auto-generated `\tableofcontents`, `\listoffigures`, `\listoftables`. | None |
| `chapters/00-abbreviations.tex` | List of Abbreviations | Alphabetical two-column table of all 24 domain/engineering acronyms (`AI`, `API`, `ASGI`, `CI/CD`, `CRUD`, `DAL`, `DTO`, `ERD`, `GPS`, `HTTP`, `JSON`, `JWT`, `LLM`, `OAuth2`, `ORM`, `OSM`, `OSRM`, `POI`, `RBAC`, `REST`, `RLS`, `SPA`, `SSE`, `WS`). | `[TABLE]` Abbreviations table |

---

## CHAPTER 1. INTRODUCTION (`chapters/01-introduction.tex` — ~5 pages)

**Chapter Goal**: Establish the real-world group planning problem, state measurable engineering objectives, define honest scope boundaries, and present how 6 engineers delivered the platform in parallel.

### 1.1 Context and Motivation (`\label{sec:context-motivation}`)
- **Định viết gì**:
  - Thực trạng lên lịch đi chơi / du lịch nhóm nhỏ (2–10 người: sinh viên, bạn bè, đồng nghiệp) hiện nay.
  - Phân tích trực diện 3 điểm nghẽn thực tế: nhảy qua lại 5+ ứng dụng (chat, Google Maps, tìm quán/khách sạn, ghi chú), xung đột ngân sách/khẩu vị/nhịp độ, và trôi ngữ cảnh khiến 1 người phải gánh toàn bộ lịch trình.
  - Vì sao các công cụ AI đơn lẻ hiện tại vẫn thất bại trong bối cảnh **nhiều người cùng quyết định theo thời gian thực**.
- **Hình ảnh / Sơ đồ**: `[DIAGRAM | TO DRAW]` `fig:problem-vs-tripmate` (`figures/fig-1-1-problem-vs-tripmate.png`) — So sánh trực quan quy trình thủ công phân mảnh vs. phòng cộng tác hợp nhất TripMate AI.

### 1.2 Problem Statement (`\label{sec:problem-statement}`)
- **Định viết gì**:
  - Phát biểu ngắn gọn, sắc nét 3 bài toán kỹ thuật cần giải quyết:
    1. *Collaboration & Context Fragmentation*: Hợp nhất chat, trạng thái chuẩn bị, bình chọn và bản đồ trong 1 trạng thái đồng bộ thời gian thực.
    2. *Consensus Deadlock & Token Waste*: Tránh gọi API địa điểm tốn kém trước khi nhóm thống nhất khung hướng đi.
    3. *LLM Spatial & Temporal Hallucinations*: Chống địa điểm ảo, giờ mở cửa sai múi giờ, cụm điểm quá xa hoặc trùng lặp giữa các ngày.

### 1.3 Project Objectives (`\label{sec:objectives}`)
- **Định viết gì**:
  - Chia 2 nhóm mục tiêu có thể kiểm chứng được ở Chương 6:
    - **Product Objectives**: Quy trình đồng thuận 2 giai đoạn (*Macro Consensus* -> *Micro Curation* -> *Final Lock*), lịch trình thích ứng không ghi đè (*Living Itinerary*), xuất PDF tiếng Việt/`.ics`, mạng bạn bè & nhật ký chuyến đi.
    - **Technical Objectives**: AI Agent hợp nhất kiểm chứng 4 tầng (schema, live map/web check, OSRM/Haversine + `+07:00` time/category guard, candidate voting), đồng bộ WebSocket + Redis Pub/Sub độ trễ thấp, kiến trúc sạch sẵn sàng triển khai Multi-Cloud.

### 1.4 Scope and Limitations (`\label{sec:scope-limitations}`)
- **Định viết gì**:
  - Đối tượng: nhóm 2–10 người; 2 chế độ chuyến đi trong code (`DAY_HANGOUT`, `VACATION`).
  - Phạm vi địa lý: Việt Nam và các điểm đến ASEAN miễn thị thực.
  - Ranh giới ngoài phạm vi (nêu thẳng để hội đồng thấy tính thực tế): không tích hợp cổng thanh toán trực tuyến, không xử lý thủ tục visa, chưa xây ứng dụng di động native iOS/Android.

### 1.5 Team Organization and Contributions (`\label{sec:team-organization}`)
- **Định viết gì**:
  - Cơ chế làm việc song song 6 thành viên bằng **Contract-First OpenAPI** + **MSW mocks** (`frontend/src/mocks/`) + **AI fixtures** (`backend/app/ai_agents/fixtures/`) giúp Frontend, Backend và AI không chờ nhau.
- **Bảng & Sơ đồ**:
  - `[TABLE]` `tab:team-roles` — Phân công vai trò & sở hữu module của 6 thành viên (Tạ Quang Huy, Hà Đăng Huy, Phạm Đình Ánh Dương, Nguyễn Minh Đức, Nguyễn Tùng Dương, Đinh Tiến Luân).
  - `[DIAGRAM | TO DRAW]` `fig:contract-first-workflow` (`figures/fig-1-2-contract-first-workflow.png`) — Quy trình phát triển song song 6 track.

### 1.6 Report Organization (`\label{sec:report-organization}`)
- **Định viết gì**: 1 đoạn ngắn tóm tắt mạch nội dung từ Chương 2 đến Chương 7 (không lặp lại mục lục).

---

## CHAPTER 2. THEORETICAL BACKGROUND AND RELATED WORK (`chapters/02-background-related-work.tex` — ~7 pages)

**Chapter Goal**: Present only the concepts, architectural trade-offs, technologies, and prior work directly needed to justify TripMate AI's engineering decisions (avoiding textbook padding).

### 2.1 Software Architecture and Real-Time Collaboration (`\label{sec:arch-patterns}`)
- **Định viết gì**:
  - Clean Layered Architecture / Modular Monolith (Router -> Service -> Repository/DAL -> External Adapter) và lý do chọn thay vì microservices cho nhóm 6 người.
  - Kiến trúc bất đồng bộ & thời gian thực: tách đường REST/WS nhẹ (FastAPI Gateway) khỏi tác vụ AI nặng (Worker) qua **Redis Streams (`XADD`/`XREADGROUP`)**, phát sóng đa kết nối qua **Redis Pub/Sub** và **2 kênh WebSocket** (Room WS & User WS).

### 2.2 LLM Agents and Grounding Techniques (`\label{sec:llm-grounding}`)
- **Định viết gì**:
  - So sánh text-based ReAct truyền thống với **Structured Tool-Calling** qua OpenAI-compatible SDK (`AsyncOpenAI`) + Pydantic schema validation.
  - Cơ chế **Typed State-Machine Checkpointing** lưu trạng thái JSONB để phục hồi qua nhiều lượt chat/restart worker.
  - Kỹ thuật chống ảo giác địa lý: đối soát POI thời gian thực (`GG_Place` / Google Places / OSM Nominatim), tính khoảng cách đường bộ **OSRM Matrix** với fallback **Haversine**, và bảo vệ gọi API ngoài bằng **Circuit Breaker (`PyBreaker`)**.
- **Sơ đồ**:
  - `[DIAGRAM | READY]` `fig:react-to-toolcalling` (`backend/app/ai_agents/diagrams/Evolutionfromtext-basedReActtotool-callingReAct.png`).
  - `[DIAGRAM | READY]` `fig:openai-toolcalling` (`backend/app/ai_agents/diagrams/openio_toolcalling.png`).

### 2.3 Technology Stack (`\label{sec:tech-stack}`)
- **Định viết gì**:
  - Lý do chọn từng công nghệ dựa trên `requirements.txt` và `package.json` thật:
    - Frontend: React 19.2, TypeScript 6, Vite 8, Tailwind CSS 3.4, Zustand 5, TanStack Query 5, Leaflet 1.9, MSW 2.15, `oxlint`.
    - Backend & Data: FastAPI, SQLAlchemy Async, `asyncpg`, Alembic, PostgreSQL (Supabase + Supavisor / Docker Postgres 15), Redis (Upstash / Redis 7).
    - AI, Grounding & Export: `openai` SDK + DeepSeek (fallback OpenAI/Gemini), `GG_Place` (`curl_cffi`), OSRM, `PyBreaker`, `fpdf2`, OpenTelemetry.
- **Bảng & Sơ đồ**:
  - `[TABLE]` `tab:tech-stack` — Bảng tổng hợp tầng công nghệ, phiên bản và lý do lựa chọn.
  - `[LOGO + DIAGRAM | TO DRAW]` `fig:tech-stack-layers` (`figures/fig-2-3-tech-stack-layers.png`) — Sơ đồ tầng công nghệ kèm logo chính thức.

### 2.4 Related Work and Comparative Analysis (`\label{sec:related-work}`)
- **Định viết gì**:
  - Phân tích điểm mạnh/hạn chế của 4 nhóm giải pháp hiện có: (1) Google Maps + ghi chú thủ công, (2) Chat nhóm (Zalo/Messenger), (3) Ứng dụng AI tạo lịch đơn người dùng (ChatGPT, Wanderlog), (4) Nghiên cứu học thuật về hệ thống Multi-Agent du lịch.
  - Chốt khoảng trống thị trường & kỹ thuật mà TripMate AI lấp đầy.
- **Bảng**: `[TABLE]` `tab:related-work-comparison` — Ma trận so sánh 6 tiêu chí (Realtime multi-user, Two-Stage Consensus, Geo-clustering/OSRM, Grounding chống ảo giác, Living Itinerary không ghi đè, Tiện ích cộng tác tích hợp).

---

## CHAPTER 3. SYSTEM ANALYSIS AND REQUIREMENTS (`chapters/03-system-analysis.tex` — ~8 pages)

**Chapter Goal**: Formalize exact functional requirements, testable non-functional SLAs, actor roles, and primary use-case workflows that directly govern design (Ch. 4) and verification (Ch. 6).

### 3.1 Functional Requirements (`\label{sec:functional-requirements}`)
- **3.1.1 Authentication, Profiles, and Social Graph** (`\label{sec:fr-auth-social}`):
  - Đăng ký/đăng nhập email + mật khẩu (`bcrypt` + JWT Access/Refresh cookie rotation), xác thực & đặt lại mật khẩu qua **6-digit Email OTP**, đăng nhập **Google/Facebook OAuth2**.
  - Hồ sơ cá nhân (ảnh bìa, avatar, bio, quote, sở thích, lưu ý ăn uống, `user_posts`, `app_settings`), tìm bạn và kết bạn xác nhận 2 chiều (`friendships`).
- **3.1.2 Collaborative Rooms and Access Policies** (`\label{sec:fr-rooms}`):
  - Tạo phòng, mã/link mời, 3 chế độ `InvitePolicy` (`APPROVAL_REQUIRED`, `FRIENDS_AUTO`, `INSTANT`), duyệt yêu cầu tham gia (`event_join_requests`), rời/xóa phòng.
  - Phân quyền 2 cấp: Quản trị phòng (`EventRole.HOST`) vs. Quản trị hệ thống (`SystemRole.ADMIN`).
- **3.1.3 Two-Stage Consensus and AI Planning** (`\label{sec:fr-ai-planning}`):
  - Chat nhóm realtime + mention `@TripMate`, đồng bộ trạng thái sẵn sàng (`ready_members`) và Prep Form (`update_trip_facts`).
  - Stage 1 Macro Consensus (phương án hướng đi, chủ đề từng ngày, Host khóa `Macro Lock`).
  - Stage 2 Micro Curation (sinh trạm tuần tự progressive per-stop, bình chọn ứng viên, thêm/sửa trạm giữa lịch, rổ dự phòng đổi 1 chạm, Host khóa `Final Lock`) và thích ứng trong chuyến đi (*Living Itinerary* `v2 -> v3`).
- **3.1.4 Maps, Export, Checklists, and Trip Memories** (`\label{sec:fr-supporting}`):
  - Bản đồ Leaflet hiển thị trạm & tuyến đường, xuất lịch trình PDF tiếng Việt (`fpdf2`) & `.ics`, checklist hành lý đồng bộ realtime, nhật ký chuyến đi (`trip_memories`) kèm like & bình luận lồng nhau (`memory_comments`).

### 3.2 Non-Functional Requirements (`\label{sec:non-functional-requirements}`)
- **Định viết gì**:
  - Đặt ngưỡng định lượng rõ ràng để kiểm chứng ở Chương 6: độ trễ REST CRUD (p95), độ trễ đồng bộ WebSocket, trần RAM AI Worker ($\le 512$\,MB), timeout mạch ngắt `PyBreaker` (2.5s), bảo mật OWASP (JWT/HSTS/TrustedHost/Rate Limit/`bleach`), tương thích responsive (Mobile/Tablet/Desktop) và song ngữ `VI`/`EN`.
- **Bảng**: `[TABLE]` `tab:nfr-targets` — Danh mục NFR kèm ngưỡng mục tiêu và phương pháp kiểm thử.

### 3.3 Use Case Modeling (`\label{sec:use-case-modeling}`)
- **Định viết gì**:
  - Mô tả 5 actor (`Guest`, `Registered Member`, `Room Host`, `System Admin`, `AI Agent`) và phạm vi quyền hạn.
- **Sơ đồ & Bảng**:
  - `[DIAGRAM | READY]` `fig:usecase-overall` (`diag/USECASE.png`, file gốc `diag/Usecaseoverall.mdj`).
  - `[TABLE]` `tab:rbac-matrix` — Ma trận phân quyền RBAC giữa Guest / Member / Host / System Admin.

### 3.4 Use Case Specifications (`\label{sec:use-case-specs}`)
- **Định viết gì**:
  - Đặc tả ngắn gọn (Preconditions, Main Flow, Alternative/Error Flows, Postconditions) cho 6 Use Case trọng yếu: `UC-01` Auth/OTP/OAuth2, `UC-02` Room Creation & InvitePolicy, `UC-03` Two-Stage Consensus Planning, `UC-04` Candidate Voting & Living Itinerary Swap, `UC-05` Export PDF/.ics & Memories, `UC-06` System Admin Monitoring.
- **Bảng & Sơ đồ**:
  - `[TABLE]` `tab:uc-specs` — Các bảng đặc tả Use Case trọng yếu.
  - `[DIAGRAM | TO DRAW]` `fig:activity-consensus` (`figures/fig-3-2-activity-consensus.png`) — Activity Diagram toàn bộ vòng đời đồng thuận 2 giai đoạn.

---

## CHAPTER 4. SYSTEM ARCHITECTURE AND DESIGN (`chapters/04-system-design.tex` — ~11 pages)

**Chapter Goal**: Detail the complete engineering blueprint across cloud infrastructure, database schema, real-time protocols, AI agent orchestration, and frontend architecture—strictly matching the actual codebase.

### 4.1 High-Level Cloud Architecture (`\label{sec:cloud-architecture}`)
- **Định viết gì**:
  - Phân tách 5 khối vận hành: Frontend SPA (Vercel), Backend Gateway (Render FastAPI), AI Worker (Render Python AsyncIO), PostgreSQL (Supabase + Supavisor Pooler port 6543), Redis (Upstash Streams + Pub/Sub + L2 Cache).
  - Phân biệt rõ luồng đồng bộ (REST API, SSE fallback) và luồng bất đồng bộ (Gateway -> Redis Streams `ai:tasks` -> Worker -> PostgreSQL -> Redis Pub/Sub -> WebSocket).
- **Sơ đồ**: `[DIAGRAM | TO DRAW]` `fig:cloud-architecture` (`figures/fig-4-1-cloud-architecture.png`).

### 4.2 Database Design (`\label{sec:database-design}`)
- **Định viết gì**:
  - Kiến trúc **2 schema** trong PostgreSQL (`core`: 16 bảng nghiệp vụ, `checkpoints`: 1 bảng JSONB `agent_checkpoints` = **17 bảng**):
    - *Nhóm người dùng & xã hội*: `users`, `user_posts`, `friendships`.
    - *Nhóm phòng & cộng tác*: `events`, `event_members`, `event_join_requests`, `invitations`, `room_live_states`, `chat_messages`.
    - *Nhóm lịch trình & AI*: `plans`, `plan_stops`, `plan_votes`, `agent_logs`, `checkpoints.agent_checkpoints`.
    - *Nhóm tiện ích chuyến đi*: `trip_memories`, `memory_comments`, `checklist_items`.
  - Giải thích cơ chế quản lý phiên bản không ghi đè trực tiếp trên `core.plans` (`version_number`, `parent_plan_id`, `change_summary`) và `core.plan_stops` (`status`, `replaced_by_stop_id`), cùng chiến lược index và RLS.
- **Sơ đồ & Bảng**:
  - `[DIAGRAM | TO DRAW]` `fig:erd` (`figures/fig-4-2-erd.png`) — ERD chuẩn hóa 17 bảng (2 schema `core` + `checkpoints`).
  - `[TABLE]` `tab:db-tables` — Bảng mô tả 17 bảng CSDL, khóa chính/ngoại và vai trò.

### 4.3 Backend Gateway and Real-Time Protocol Design (`\label{sec:backend-realtime-design}`)
- **Định viết gì**:
  - Cấu trúc phân lớp trong `backend/app/`: 17 router `/api/v1/*`, lớp `services/`, `repositories/`, `middleware/input_filter.py`.
  - Chuỗi Security Middleware trong `app/main.py`: `CORSMiddleware`, `SecurityHeadersMiddleware` (HSTS production), `TracingMiddleware` (OpenTelemetry), `TrustedHostMiddleware`, Rate Limiter (`core/rate_limit.py`) và `bleach` sanitization (`core/sanitization.py`).
  - Thiết kế **Gateway Input Filter** (`filter_service.py`) lọc tin nhắn chat thường vs. `@TripMate` để tránh gọi AI lãng phí.
  - Thiết kế 2 kênh WebSocket (`/ws/rooms/{room_id}` và `/ws/user`) và danh sách event types.
- **Sơ đồ**:
  - `[DIAGRAM | READY]` `fig:seq-realtime-chat` (`diag/REALTIME CHAT.png`).
  - `[DIAGRAM | TO DRAW]` `fig:seq-auth-room-join` (`figures/fig-4-4-seq-auth-room-join.png`) — Sequence Diagram xác thực JWT/OTP/OAuth2 và chính sách vào phòng `InvitePolicy`.

### 4.4 Unified AI Agent and Four-Tier Grounding Design (`\label{sec:ai-agent-design}`)
- **Định viết gì**:
  - **Two-Phase State Machine** (`state_machine.py`): `MACRO_PLANNING` -> `MICRO_CURATION` -> `FINALIZED` với lock invariants bảo vệ trạng thái đã chốt.
  - **Model Abstraction Layer** (`model_abstraction.py`): DeepSeek (`deepseek-chat` / `deepseek-reasoner`) làm primary, tự động fallback sang OpenAI (`gpt-4o`) hoặc Gemini qua chuẩn `AsyncOpenAI`.
  - **5 Role-Scoped Toolkits** (`toolkits.py`) + `qa_tools` có quyền ghi có kiểm soát trong `worker.py` (không bao giờ tự ý khóa kế hoạch — Host giữ quyền khóa cuối).
  - **Four-Tier Grounding Pipeline**:
    1. *Tier 1 — Strict Schema*: Pydantic v2 validation (`schemas.py`).
    2. *Tier 2 — Live Map & Web Verification*: `GG_Place` (`GoogleMapsWebClient` via `gmaps_adapter.py`) + Google Places API + OSM Nominatim fallback.
    3. *Tier 3 — Spatial, Temporal & Category Guards*: OSRM travel-time matrix (`routing_and_reviews_service.py`) với Haversine fail-open (`geo_clustering.py`), guard múi giờ địa phương `+07:00`, cân bằng category POI và chống trùng trạm chéo ngày.
    4. *Tier 4 — Candidate Voting & Progressive Unlock*: Cung cấp 2–3 ứng viên thật + rổ dự phòng để nhóm tự bình chọn/đổi điểm.
- **Sơ đồ**:
  - `[DIAGRAM | READY]` `fig:consensus-grounding` (`diag/Two-Stage Consensus & Grounding.png`).
  - `[DIAGRAM | READY]` `fig:agent-context-design` (`backend/app/ai_agents/diagrams/THEEXECUTIONCONTEXT-CENTEREDDESIGN.png`).
  - `[DIAGRAM | TO DRAW]` `fig:seq-micro-curation` (`figures/fig-4-7-seq-micro-curation.png`) — Sequence Diagram Phase 2 progressive per-stop curation.

### 4.5 Frontend Workspace and UI/UX Design (`\label{sec:frontend-design}`)
- **Định viết gì**:
  - Hệ thống Design Tokens phẳng (`styles/theme.ts`), bố cục **3-Pane Workspace** trên Desktop (`ChatPanel` — `PrepStageView`/`TimelinePanel` — `MapPanel`) kèm `WorkspaceDock`, và thanh chuyển tab trên Mobile.
  - Luồng quản lý trạng thái kết hợp: REST (`apiClient.ts`) + React Query + Zustand (`useAppStore.ts`) + WebSocket realtime (`wsClient.ts`) + song ngữ `en`/`vi` (`i18n/`).
- **Sơ đồ**: `[DIAGRAM | TO DRAW]` `fig:workspace-wireframe` (`figures/fig-4-8-workspace-wireframe.png`).

---

## CHAPTER 5. SYSTEM IMPLEMENTATION (`chapters/05-implementation.tex` — ~10 pages)

**Chapter Goal**: Document how the architecture in Chapter 4 is realized in actual code, highlighting non-trivial engineering solutions rather than pasting raw boilerplate.

### 5.1 Repository Structure and Development Workflow (`\label{sec:repo-structure}`)
- **Định viết gì**:
  - Tổ chức 3 khối mã nguồn chính: `backend/` (Clean Architecture + 11+ Alembic migrations), `frontend/` (Feature-Sliced `features/`, `components/`, `lib/`, `store/`, `mocks/`), và `GG_Place/` (client Google Maps Web tách rời có thể mount vào Docker qua `PYTHONPATH`).
- **Sơ đồ**: `[DIAGRAM | TO DRAW]` `fig:module-dependency` (`figures/fig-5-1-module-dependency.png`).

### 5.2 Authentication, Social Graph, and Room Policy (`\label{sec:impl-auth-rooms}`)
- **Định viết gì**:
  - Hiện thực JWT access/refresh rotation với `httpOnly` cookie (`auth_service.py`, `core/security.py`), luồng 6-digit Email OTP (`email_service.py`), OAuth2 callback Google/Facebook (`core/oauth.py`).
  - Hiện thực quan hệ bạn bè 2 chiều (`friendships`), bài viết hồ sơ (`user_posts`) và logic kiểm tra `InvitePolicy` (`APPROVAL_REQUIRED`, `FRIENDS_AUTO`, `INSTANT`) khi tham gia phòng qua mã/link mời.

### 5.3 Two-Stage Consensus and AI Worker Pipeline (`\label{sec:impl-ai-worker}`)
- **Định viết gì**:
  - Phân tích **2 đường thực thi AI** trong hệ thống thật:
    1. *Async Worker (`app/worker.py`)*: lắng nghe Redis Streams `ai:tasks` (consumer group `tripmate-ai-workers`), nạp ngữ cảnh qua `AgentContextLoader`, phục hồi checkpoint qua `AgentCheckpointDAL`, thực thi `update_trip_facts` đồng bộ ngay về `events` & `room_live_states`, progressive curation (`commit_next_stop`), chỉnh sửa lịch giữa chừng (`insert_plan_stop`, `update_open_stop`, `add_stop_candidate_option`), checklist/flight/route tools (`flight_service.py` bọc `plane_ticket`), và `PyBreaker` fail-open cho các API ngoài (Places, Weather OpenWeather/Open-Meteo, Currency ExchangeRate).
    2. *Direct SSE Fallback (`api/v1/ai.py`)*: endpoint `/api/v1/ai/chat/stream` phục vụ hỏi đáp chỉ đọc (`build_chat_qa_toolkit`) khi tin nhắn không được enqueue sang Worker.
- **Sơ đồ**: `[DIAGRAM | READY]` `fig:agent-five-methods` (`backend/app/ai_agents/diagrams/FiveCoreMethodAgentImplementation.png`).

### 5.4 Interactive Map, Export, and Living Itinerary (`\label{sec:impl-map-export}`)
- **Định viết gì**:
  - Đồng bộ bản đồ Leaflet (`MapPanel.tsx`) kèm guard chống crash `flyTo` khi viewport đang ẩn trên Mobile/tab.
  - Cơ chế *Living Itinerary* không ghi đè (`plan_history_service.py` + `adapt_finalized_stop`): clone `v2 -> v3`, đánh dấu trạm cũ `SKIPPED_ON_TRIP`, chèn trạm mới `ADAPTED_ON_TRIP` trỏ `replaced_by_stop_id`.
  - Xuất **PDF tiếng Việt** bằng **`fpdf2`** (`export_service.py`) hỗ trợ fallback từ UI snapshot (`ExportPdfSnapshotRequest`), và xuất lịch **`.ics`** (`calendar_service.py`) chuẩn múi giờ `+07:00`.
- **Sơ đồ**: `[DIAGRAM | TO DRAW]` `fig:living-itinerary-versioning` (`figures/fig-5-3-living-itinerary-versioning.png`).

### 5.5 API Specification Summary (`\label{sec:api-summary}`)
- **Định viết gì**:
  - Tóm tắt nhóm chức năng của toàn bộ **17 router `/api/v1/*`** (`auth`, `users`, `events`, `checklist`, `chat`, `invitations`, `places`, `plans`, `votes`, `ai`, `utils`, `export`, `friends`, `memories`, `room_state`, `admin`, `ws`), endpoint `/api/healthz`, và 2 kênh WebSocket (bảng chi tiết từng endpoint đặt ở Phụ lục A.2 để thân báo cáo không bị loãng).
- **Bảng**: `[TABLE]` `tab:api-router-summary` — Tóm tắt 17 nhóm REST router và 2 kênh WebSocket.

---

## CHAPTER 6. TESTING, EVALUATION, AND DEPLOYMENT (`chapters/06-evaluation-results.tex` — ~13 pages)

**Chapter Goal**: Provide concrete, reproducible evidence answering every objective in Chapter 1 and every requirement/NFR in Chapter 3, plus honest error analysis.

### 6.1 Evaluation Methodology and Test Setup (`\label{sec:eval-methodology}`)
- **Định viết gì**:
  - Môi trường kiểm thử (Local Docker Postgres 15 + Redis 7 và Cloud Staging).
  - Bộ công cụ kiểm thử & đánh giá có sẵn trong repo: **92 file `pytest`**, harness benchmark AI `backend/tests/evaluation/grounding_benchmark.py`, bộ tải `backend/tests/load_test/locustfile.py` + `sla.py`, kiểm tra tĩnh & contract frontend (`tsc -b`, `oxlint`, `vite build`, `test:types`).
  - Định nghĩa các chỉ số đo đạc (pass rate, grounding validity rate, distance/time violation rate, API p50/p95, Worker peak RAM).

### 6.2 Functional and Integration Testing (`\label{sec:functional-tests}`)
- **Định viết gì**:
  - Tổng hợp kết quả chạy toàn bộ **92 file `pytest`** chia theo 8 nhóm chức năng (Auth/OTP/OAuth, RBAC/Security, Events/Join Policy, Consensus/Locks/Swaps, AI Agent/Toolkits & chuỗi regression Round 2–18, External APIs/Cache/OSRM, Export PDF/`.ics`, Social/Memories/Checklist) cùng kết quả kiểm tra Frontend.
- **Bảng**: `[TABLE]` `tab:functional-test-summary` — Bảng kết quả pass/fail theo từng nhóm module (điền số liệu chạy thật trước khi chốt).

### 6.3 AI Agent Grounding and End-to-End Case Study (`\label{sec:ai-case-study}`)
- **Định viết gì**:
  - Kết quả định lượng từ `grounding_benchmark.py` (tỷ lệ POI có tọa độ/Place ID thật, tuân thủ khoảng cách OSRM/Haversine, không trùng giờ `+07:00`, không lặp địa điểm chéo ngày).
  - **End-to-End Case Study** một chuyến đi nhóm thực tế (từ nhập Prep Form / `update_trip_facts` -> Macro Lock -> progressive Micro Curation -> Final Lock -> thích ứng trời mưa `v2 -> v3`), trình bày đầy đủ chuyển trạng thái, danh sách trạm và kiểm tra quãng đường.
- **Bảng & Ảnh**:
  - `[TABLE]` `tab:case-study-itinerary` — Chuyển trạng thái và lịch trình hoàn chỉnh của Case Study.
  - `[TABLE]` `tab:grounding-metrics` — Chỉ số grounding & tuân thủ ràng buộc trên tập kịch bản benchmark.
  - `[SCREENSHOT | TO CAPTURE]` `fig:case-study-route` (`figures/fig-6-1-case-study-route.png`) — Ảnh bản đồ Leaflet của tuyến đường Case Study.

### 6.4 Performance, Security, and Load Testing (`\label{sec:perf-security-tests}`)
- **Định viết gì**:
  - Kết quả chạy `locustfile.py` đối chiếu trực tiếp với ngưỡng `sla.py` và NFR Chương 3 (latency p50/p95, throughput, tỷ lệ lỗi, RAM AI Worker).
  - Tổng hợp kết quả kiểm thử bảo mật từ các suite thật: `test_auth_security_audit.py`, `test_security_injection_fixes.py`, `test_security_middlewares.py`, `test_input_sanitization_and_prompt_defense.py`, `test_roles_guard.py`.
- **Bảng & Biểu đồ**:
  - `[TABLE]` `tab:perf-sla-results` — So sánh kết quả đo thực tế với ngưỡng NFR/SLA.
  - `[CHART | TO CAPTURE]` `fig:locust-benchmark` (`figures/fig-6-2-locust-benchmark.png`) — Biểu đồ latency p50/p95 và throughput theo tải đồng thời.

### 6.5 Visual Results (`\label{sec:visual-results}`)
- **Định viết gì**: Trình bày có chú thích các màn hình sản phẩm thực tế theo đúng hành trình người dùng (6 nhóm ảnh):
  - `[SCREENSHOT | TO CAPTURE]` `fig:ui-landing-auth` (`figures/fig-6-3-ui-landing-auth.png`) — Landing Page, Planning Bar & Auth/OTP/OAuth2.
  - `[SCREENSHOT | TO CAPTURE]` `fig:ui-workspace-macro` (`figures/fig-6-4-ui-workspace-macro.png`) — 3-Pane Workspace ở Stage 1 Macro Consensus.
  - `[SCREENSHOT | TO CAPTURE]` `fig:ui-workspace-micro` (`figures/fig-6-5-ui-workspace-micro.png`) — Stage 2 Micro Curation (voting cards, progressive unlock, rổ dự phòng 1-Click Swap, pin bản đồ).
  - `[SCREENSHOT | TO CAPTURE]` `fig:ui-export-pdf-history` (`figures/fig-6-6-ui-export-pdf-history.png`) — Xuất PDF tiếng Việt (`fpdf2`) / `.ics` & Plan History (`v1 -> v2 -> v3`).
  - `[SCREENSHOT | TO CAPTURE]` `fig:ui-social-memories` (`figures/fig-6-7-ui-social-memories.png`) — Tìm bạn, hồ sơ công khai, Checklist & Trip Memories.
  - `[SCREENSHOT | TO CAPTURE]` `fig:ui-admin-telemetry` (`figures/fig-6-8-ui-admin-telemetry.png`) — Room Host Admin & System Admin (`agent_logs` token/latency).

### 6.6 Cloud Deployment and Observability (`\label{sec:cloud-deployment}`)
- **Định viết gì**:
  - Trình bày 3 pipeline GitHub Actions (`.github/workflows/ci.yml`, `cd-backend.yml`, `cd-frontend.yml`), cấu hình `vercel.json`, `render.yaml`, `Dockerfile.prod`, `Dockerfile.worker`, keep-alive `/api/healthz`, OpenTelemetry (`core/telemetry.py`) và giám sát token/độ trễ qua `core.agent_logs`.
- **Ảnh**: `[SCREENSHOT | TO CAPTURE]` `fig:cicd-pipeline` (`figures/fig-6-9-cicd-pipeline.png`) — Trạng thái GitHub Actions CI/CD xanh & dịch vụ live.

### 6.7 Discussion and Error Analysis (`\label{sec:discussion}`)
- **Định viết gì**:
  - Phân tích khách quan điểm mạnh kiến trúc và các lỗi/hạn chế thực tế gặp phải trong quá trình thử nghiệm:
    1. Giới hạn tốc độ/chặn từ API địa điểm & vé máy bay bên thứ ba -> cách `PyBreaker` + cache L2 + OSM fallback xử lý.
    2. Trường hợp OSRM công cộng chậm/timeout -> cơ chế fail-open về Haversine.
    3. Sự khác biệt giữa kênh SSE chỉ đọc (`/api/v1/ai/chat/stream`) và Worker Redis Streams có write tools khi người dùng nhắn thiếu ngữ cảnh cùng `@TripMate`.
    4. Độ trễ cold-start trên gói Cloud free tier.

---

## CHAPTER 7. CONCLUSION AND FUTURE WORK (`chapters/07-conclusion.tex` — ~3 pages)

**Chapter Goal**: Close the loop directly against Chapter 1 objectives using only verified Chapter 6 results, then propose realistic engineering extensions.

### 7.1 Conclusion (`\label{sec:conclusion}`)
- **Định viết gì**: Tổng kết ngắn gọn những gì đã xây dựng và chứng minh được (Two-Stage Consensus, Four-Tier Grounding với `GG_Place`/OSRM/`+07:00`, cộng tác realtime 3 cột, CSDL 17 bảng + checkpoint JSONB, triển khai Multi-Cloud) — mọi nhận định bám đúng kết quả Chương 6, không phóng đại.

### 7.2 Future Work (`\label{sec:future-work}`)
- **Định viết gì**: 4 hướng phát triển kỹ thuật xuất phát trực tiếp từ hạn chế thực tế hiện tại:
  1. Bổ sung tầng tìm kiếm ngữ nghĩa `vectors` (`pgvector`) lưu sở thích nhóm qua nhiều chuyến đi.
  2. Hợp nhất/chuyển tiếp mượt giữa đường chat SSE và Worker để mọi tương tác `@TripMate` đều nhất quán quyền công cụ.
  3. Đóng gói ứng dụng di động (PWA nâng cao / React Native + Push Notification).
  4. Mở rộng tích hợp đặt chỗ trực tiếp và chia chi phí nhóm (*expense splitting & settlement*).

---

## REFERENCES & APPENDIX (~6 pages)

- **References** (`report/references.bib`, IEEE numeric): Bài báo khoa học về LLM travel planning / grounding / multi-agent systems + tài liệu chính thức của FastAPI, React, Supabase, Upstash, DeepSeek, OSRM, Leaflet.
- **Appendix A** (`chapters/a-appendix.tex`):
  - **A.1 Local Development and Deployment Setup** (`\label{sec:app-local-setup}`): Biến môi trường `.env`, Docker Compose Postgres 15 / Redis 7, Alembic upgrade, lệnh chạy BE / AI Worker / FE.
  - **A.2 Complete REST API and WebSocket Reference** (`\label{sec:app-api-reference}`): Bảng đầy đủ toàn bộ endpoint của 17 router `/api/v1/*` và payload các sự kiện WebSocket.
  - **A.3 Team Contribution and Milestone Log** (`\label{sec:app-team-log}`): Các mốc sprint và tổng hợp đóng góp/PR theo từng thành viên.

---

## QUALITY GATE BEFORE DRAFTING (From `style-sheet.md`)
- Câu tiếng Anh ngắn gọn, trực diện (trung bình 15–20 từ/câu, tách câu > 25–30 từ), không dùng từ sáo AI (*delve, pivotal, seamless, showcase, tapestry, in recent years, it is worth noting that*), không dùng dấu gạch ngang dài (`---`) trong văn xuôi, không lặp chuỗi *Moreover/Furthermore/Additionally*.
- Mọi nhận định định lượng đều phải trỏ tới `\cref{tab:...}`, `\cref{fig:...}` hoặc `\cite{...}`.
- Mọi hình/bảng/mục khi viết vào `.tex` phải khớp 1-1 với `\label{...}` đã định nghĩa trong bản dàn ý này và kiểm tra qua `lint_report.py`.
