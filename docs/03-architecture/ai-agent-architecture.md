# 🤖 AI Agent Architecture: Unified DeepSeek-V4 & Four-Tier Grounding
## Dự án: TripMate AI — Intelligent Group Activity & Travel Planning Platform

> Tài liệu kỹ thuật chi tiết về kiến trúc **AI Agent hợp nhất (Unified AI Agent)**, mô hình suy luận **DeepSeek-V4**, máy trạng thái 2 pha thuần **Python AsyncIO + OpenAI Python SDK (`AsyncOpenAI`)**, tầng trừu tượng hóa mô hình (**Model Abstraction Layer**), và hàng rào 4 tầng chống ảo giác (**Four-Tier Grounding Pipeline**), bám sát 100% Mục 3, Hình 2 và Hình 3 trong Technical Proposal và quyết định kiến trúc [ADR-001](adr/ADR-001-pure-openai-sdk-agent.md).

---

## 🧠 1. Kiến Trúc AI Agent Hợp Nhất & Cơ Chế Kích Hoạt Tương Tác

### 1.0. Phân Định: Lúc Nào Chat Thường, Lúc Nào Gọi Agent Bắt Đầu Làm Việc?
Trong phòng cộng tác, các thành viên liên tục trao đổi với nhau. Để tối ưu trải nghiệm và tiết kiệm chi phí vận hành, hệ thống phân định rạch ròi giữa **Kênh Chat Nhóm Thông Thường** và **Hai Chế Độ Kích Hoạt AI Agent**:

1. **Kênh Chat Nhóm Thông Thường (Group Channel - `message_type = 'CHAT'`)**:
   - Các thành viên nhắn tin trao đổi tự do, bàn bạc, chém gió.
   - Các tin nhắn này được lưu tức thì vào bảng `core.chat_messages` để đồng bộ thời gian thực qua WebSocket, **tuyệt đối không tự động kích hoạt tiến trình AI Worker hay gọi LLM** (kể cả khi Agent đang ở trạng thái chờ bổ sung thông tin `awaiting_user_input=True`). AI trong group chat chỉ được kích hoạt khi có mention `@TripMate` / `@agent`, khi thành viên bấm **Trả lời (`metadata.reply_to`)** trực tiếp vào một tin nhắn của `@TripMate`, hoặc qua thao tác UI tường minh (`PREP_FORM`, `AGENT_TRIGGER`, `/plans/generate`, `/macro-lock`, `/adapt`).

2. **Chế Độ 1: Trợ Lý Hỏi Đáp & Gợi Ý Ẩm Thực / Du Lịch (`message_type = 'AGENT_QA'`)**:
   - **Thời điểm kích hoạt**: Khi thành viên mention `@TripMate` / `@agent` hoặc trả lời trực tiếp tin nhắn AI mà không kèm lệnh lập lịch trình (bao gồm câu hỏi giờ hiện tại `Asia/Ho_Chi_Minh`, thời tiết, tỷ giá, gợi ý quán ăn/món ăn, hoặc câu hỏi tư vấn ngay cả khi đang có `pending_questions`).
   - **Hành vi xử lý**: Agent nạp đồng thời `RoomContextSnapshot` và `AgentCheckpoint` mới nhất (đồng nhất giữa Worker và SSE `GET /api/v1/ai/chat/stream`), dùng bộ công cụ chỉ đọc (`get_current_time`, `get_room_context`, `search_places`, `get_place_details`, `get_place_reviews`, `get_weather`, `get_exchange_rate`) có failover tự động giữa nhà cung cấp có khóa và nguồn live miễn phí (`OpenWeatherMap -> Open-Meteo`, `ExchangeRate-API v6 -> open.er-api.com`, `Google Places v1 -> GG_Place`).
   - **Đầu ra**: Trả lời trực tiếp dạng tin nhắn hội thoại ngắn gọn, không lộ enum nội bộ, lưu bền vững vào `core.chat_messages` kèm `agentTrace`, **tuyệt đối không can thiệp hay sửa đổi dữ liệu Plan**.

3. **Chế Độ 2: Động Cơ Lập & Cập Nhật Lịch Trình Hai Chiều (Planning Engine - `message_type = 'AGENT_TRIGGER' | 'PREP_FORM'`)**:
   - **Hai Kênh Tiếp Cận Đồng Bộ (Chat $\leftrightarrow$ Bảng Giữa)**:
     - **Kênh 1 (Từ Chat & Phụ lục Chuẩn bị)**: Thành viên nhắn `@TripMate` hoặc gửi biểu mẫu **Phụ lục · Chuẩn bị chuyến đi** ngay trong khung Chat (Điểm đến, Thời lượng, Thời gian rảnh, Ngân sách, Sở thích). Agent đọc **đồng thời ngữ cảnh đoạn chat gần nhất** và **trạng thái Bảng giữa** (`planStage`, `prepState`, `proposals`, `activeDayTab`, `activeStopId`) để tự nhận biết nhóm đang ở bước nào / trạm nào.
     - **Kênh 2 (Từ Bảng giữa — Macro Plan & PlanStop)**: Vào phòng hiển thị sẵn **Chủ đề & Hướng đi** (Phần 1 · Hướng đi tổng thể & Phần 2 · Chủ đề từng ngày); thành viên bấm **Thích** (không có nút Dislike) hoặc gửi **Góp ý / Đề xuất cho `@TripMate`** trên cả hướng đi, chủ đề ngày lẫn từng trạm `PlanStop` để AI xem xét và bổ sung phương án mới vào danh sách bình chọn.
   - **Xử Lý Thiếu Thông Tin & Lịch Rảnh**: Thay vì chặn cứng báo lỗi form, nếu ô điểm đến để trống hoặc chat chưa đủ ý, `@TripMate` tự nhận biết nhóm chưa chốt nơi đi để đề xuất 3 điểm đến phù hợp kèm tính toán khung ngày giờ từ lịch rảnh.
   - **Hành vi xử lý**: Kích hoạt máy trạng thái 2 pha (Phase 1: Macro $\rightarrow$ Phase 2: Micro), trả về `agent_trace` minh bạch từng bước xử lý, và lưu trữ lịch sử không ghi đè (`v1 -> v2 -> v3`).

```mermaid
flowchart TD
    MSG["Tin nhắn hoặc Phụ lục Chuẩn bị từ Chat"] --> FILTER{"Bộ lọc Gateway (Input Filter)"}
    FILTER -- "Tán gẫu / Emoji thường" --> CHAT["Lưu core.chat_messages (type='CHAT')<br/>Broadcast WebSocket tới nhóm<br/>(KHÔNG gọi AI)"]
    FILTER -- "Hỏi đáp du lịch / Gợi ý món ăn" --> QA["AI Assistant Mode (type='AGENT_QA')<br/>• Giải đáp thời tiết, văn hóa, kinh nghiệm<br/>• Gợi ý đặc sản & món ăn trong quán<br/>• Trả lời trực tiếp vào Chat (Không đổi Plan)"]
    FILTER -- "Phụ lục Chuẩn bị / Lệnh hoặc Góp ý Bảng giữa" --> HAS_DEST{"Đã có điểm đến?"}
    HAS_DEST -- "Chưa có điểm đến" --> SUGGEST_DEST["Tính ngày giờ rảnh & Gợi ý 3 điểm đến phù hợp"]
    HAS_DEST -- "Đã có điểm đến" --> WORKER["Kích hoạt AI Agent Worker (OpenAI SDK)<br/>(type='AGENT_TRIGGER' / 'PREP_FORM')<br/>Đọc cả Chat + Bảng giữa -> Chạy Two-Phase State Machine"]

    style MSG fill:#f7f9fc,stroke:#12305c,stroke-width:1.5px;
    style CHAT fill:#e8f5e9,stroke:#2e7d32,stroke-width:1.5px;
    style QA fill:#fff3e0,stroke:#f57c00,stroke-width:1.5px;
    style SUGGEST_DEST fill:#eef2f7,stroke:#12305c,stroke-width:1.5px;
    style WORKER fill:#e2f4f4,stroke:#186c8e,stroke-width:2px;
```

---

### 1.1. Kiến Trúc Hai Pha Trạng Thái (Two-Phase State Execution)
Thay vì chia nhỏ thành nhiều sub-agent phân mảnh gây nghẽn độ trễ (latency bottleneck) và khó kiểm thử, TripMate AI ứng dụng **một Agent hợp nhất duy nhất chạy DeepSeek-V4 trên Python AsyncIO + OpenAI Python SDK (`AsyncOpenAI`)**, hoạt động qua 2 pha trạng thái tách biệt:

```mermaid
flowchart TD
    subgraph Row1 ["Pha 1: Lập Kế Hoạch Vĩ Mô (Macro Planning)"]
        IN["Ngữ Cảnh Phòng Chat Đã Qua Lọc<br/>• Điểm đến, Khung ngày, Ngân sách, Thành viên"]
        MACRO["Phase 1: Macro Planning State<br/>• Đề xuất số ngày, chủ đề từng buổi, nhịp độ<br/>• KHÔNG gọi API ngoài tốn phí"]
        LLM["Model Abstraction Layer (AsyncOpenAI)<br/>• Động cơ chính: DeepSeek-V4<br/>• Fallback trong suốt: GPT-4o / Gemini"]
    end

    subgraph Row2 ["Pha 2: Tuyển Chọn Chi Tiết & Tích Hợp (Micro Curation)"]
        STATE["PostgreSQL Checkpoints<br/>• Typed AgentState qua DAL<br/>• SQLAlchemy Async JSONB (checkpoints.agent_checkpoints)"]
        MICRO["Phase 2: Micro Curation State<br/>• Tra cứu Maps, Search & Khách sạn đa nguồn<br/>• Gom cụm địa lý bán kính 2-3km<br/>• Tuyển chọn pool ứng viên đạt chuẩn cho từng trạm<br/>• Gợi ý món ăn trong quán theo sở thích nhóm"]
        TOOLS["Resilient Travel APIs & DB (PyBreaker 2.5s)<br/>• Google Maps, Google Search, Google Hotels<br/>• TripAdvisor, Airbnb, Trip.com, Hotels.com<br/>• Trivago, Expedia, Klook, 12Go Asia"]
    end

    IN -->|"Kích hoạt (Trigger)"| MACRO
    MACRO <-->|"Suy luận (Reasoning)"| LLM
    IN -->|"Lưu vết (Persist)"| STATE
    MACRO -->|"Chốt đồng thuận vĩ mô (Macro Consensus)"| MICRO
    STATE <-->|"Đồng bộ State (State Sync)"| MICRO
    MICRO <-->|"Truy vấn công cụ & Ghi DB"| TOOLS

    style IN fill:#f7f9fc,stroke:#12305c,stroke-width:1.5px;
    style MACRO fill:#e2f4f4,stroke:#186c8e,stroke-width:2px;
    style LLM fill:#ffffff,stroke:#283241,stroke-width:1.5px;
    style STATE fill:#f7f9fc,stroke:#12305c,stroke-width:1.5px;
    style MICRO fill:#e2f4f4,stroke:#186c8e,stroke-width:2px;
    style TOOLS fill:#ffffff,stroke:#283241,stroke-width:1.5px;
```

#### Chi tiết 2 pha:
- **Phase 1 — Macro Planning State (Trạng Thái Lập Kế Hoạch Vĩ Mô)**: Đề xuất ngày đi, nhịp độ và chủ đề cho từng buổi sáng/chiều/tối dựa trên mong muốn của nhóm. Tuyệt đối không gọi các API du lịch bên ngoài, tiết kiệm token và chi phí. Độ trễ: $6$--$12$\,giây.
- **Phase 2 — Micro Curation State (Progressive Per-`PlanStop` Curation & Tier-4 Progressive Unlock)**: Kích hoạt sau khi Host bấm Khóa Lộ Trình Vĩ Mô (`POST .../macro-lock` -> enqueue `CURATE_NEXT_STOP`). Thay vì gộp toàn bộ 10--15 trạm nhiều ngày vào một lượt JSON khổng lồ, Agent tuyển chọn **từng `PlanStop` một** qua `commit_next_stop` (`NextStopCurationOutput`): xác thực Tier-2 trên đúng 1 trạm, kiểm tra Tier-3 Distance Guard ($\le 2.5$\,km) bám sát tọa độ các trạm đã chốt trong cùng nửa ngày, chuẩn bị sẵn 2--3 `candidate_options` thật + `backup_options` + `recommended_dishes`, ghi bổ sung không ghi đè vào `core.plan_stops` (`append_curated_stop_to_plan`) và phát `plan:updated(action="stop_curated")` chỉ trong $9$--$13$\,giây/trạm. Khi nhóm bình chọn và Host chốt trạm #N (`POST .../stops/{stop_id}/lock`), hệ thống tự động kích hoạt `CURATE_NEXT_STOP` cho trạm #N+1 bám sát tọa độ thực tế của ứng viên thắng cuộc, đồng thời cung cấp endpoint `POST /events/{event_id}/plans/{plan_id}/curate-next-stop` để chủ động tìm tiếp hoặc thử lại mà không mất các trạm đã chốt.
- **Triển khai mã nguồn (`backend/app/ai_agents/`)**:
  - `context_loader.py`: `AgentContextLoader` nạp dữ liệu thật từ PostgreSQL (`core.events`, `core.event_members` + `core.users`, `core.room_live_states`, `core.plans`/`core.plan_stops`/`core.plan_votes`, và `core.chat_messages` gần nhất) vào `RoomContextSnapshot` và đồng bộ lên `AgentState` (bao gồm đồng bộ các `PlanStop` đã chốt từ DB vào `state.plan_stops` để lượt `CURATE_NEXT_STOP` kế tiếp bám đúng tọa độ và chi phí của ứng viên thắng cuộc).
  - `model_abstraction.py`: `LLMModelAbstraction` bọc `openai.AsyncOpenAI` (DeepSeek primary, fallback GPT-4o / Gemini), quản lý `LlmRequest` / `LlmResponse` và ghi nhận token/latency từ `response.usage`.
  - `tools.py` & `toolkits.py`: `BaseTool`, `FunctionTool`, decorator `@tool`, và các bộ công cụ tách pha cho vòng lặp ReAct nguyên bản (`build_macro_toolkit`, `build_next_stop_toolkit` cho Phase 2 tuần tự từng trạm với `commit_next_stop` và bộ nhớ đệm `cached_poi_pool`, `build_micro_toolkit` tương thích ngược với `commit_micro_plan`, `build_finalized_toolkit`, `build_chat_qa_toolkit`) kèm các công cụ cam kết kiểm định nghiêm ngặt (`commit_macro_plan`, `commit_next_stop`, `commit_micro_plan`, `commit_stop_adaptation`) và công cụ hỏi người dùng (`ask_user`).
  - `state_machine.py`: `TwoPhaseStateMachine` điều phối vòng lặp ReAct (`_run_phase_loop` -> `step` -> `think` -> `act`) giữa Phase 1 (`macro_tools`, không gọi API du lịch ngoài), Phase 2 (`DEFAULT_NEXT_STOP_INSTRUCTIONS` / `micro_tools`) và Phase 3 (`finalized_tools`) dựa trên `macro_locked` / `final_locked` (Human-in-the-Loop, không bao giờ tự khóa), tiêm giờ hiện tại `Asia/Ho_Chi_Minh` (UTC+7), giới hạn `AI_MAX_STEPS_PER_SESSION = 40` theo từng lượt chạy (`turn_steps = 0`) kèm circuit breaker chống lặp lỗi công cụ liên tiếp, và ghi nhận log + `agent_trace` cho từng tool call.
  - `schemas.py` & `nodes/macro_planner.py`: `MacroDraftOutput`, `classify_budget_tier()`, `build_budget_breakdown()` và `MacroPlannerNode` thực thi Phase 1 Macro Drafting với Tier-1 strict Pydantic schema và ma trận phân bổ ngân sách (không gọi API du lịch ngoài).
  - `grounding/map_verifier.py`: `MapVerifierService` và `OSMNominatimClient` thực thi Tier-2 Live Map Check, xác thực `place_id` thật (Google Places API v1 / keyless `GGMapsWebAdapter` + OpenStreetMap Nominatim), kiểm tra sai số tọa độ GPS (Haversine) và đối chiếu giờ mở cửa thực tế (`weekday_hours`, OSM `opening_hours`, `open_now`) qua `PyBreaker`.
  - `grounding/geo_clustering.py`: `GeoClusteringService`, `optimize_route_order()`, `filter_candidates_within_radius()` và `filter_backup_options_within_radius()` thực thi Tier-3 Distance Guard, gom cụm điểm dừng trong cùng nửa ngày vào bán kính $\le 2.5$\,km ($\le 20$\,phút di chuyển) bằng công thức Haversine (kèm OSRM fallback), khử lộ trình ziczac bằng Nearest-Neighbor + 2-opt.
  - `schemas.py` (`MicroCurationOutput`) & `nodes/micro_curator.py` (`MicroCuratorNode`): Thực thi Phase 2 Micro Curation sau khi Host bật `macro_locked=True` — truy vấn Google Places & Travel Tours qua `PyBreaker` (phục hồi khi provider lỗi), lọc theo `price_level` khớp `BudgetTier`, xác thực Tier-2 (`MapVerifierService.verify_stops_batch`), gom cụm Tier-3 (`GeoClusteringService.enforce_distance_guard_async`), tính cước đưa đón sân bay 2 chiều và di chuyển nội thành theo quy mô nhóm (`estimate_airport_transfer_cost`, `estimate_local_hop_cost`), chuẩn bị sẵn tối đa 2 `BackupOption` đồng giá (`pre_fetch_backup_options`) kèm `candidate_options` cho bình chọn Tier-4, và tự động cân đối bù trừ chi phí động (`balance_itinerary_budget`).
  - `schemas.py` (`SingleStopAdaptationOutput`) & `nodes/adaptive_replanner.py` (`AdaptiveReplannerNode`): Xử lý thích ứng động trong chuyến đi (`finalized_handler` của `TwoPhaseStateMachine`) — tích hợp `WeatherService` (phát hiện cảnh báo mưa qua `PyBreaker`), tìm địa điểm trong nhà gần vị trí hiện tại (`<= 2.5 km`), xác thực Tier-2 (`MapVerifierService.verify_stop`), thay thế đúng **1 điểm dừng duy nhất** không ghi đè (`SKIPPED_ON_TRIP` + `ADAPTED_ON_TRIP`, giữ nguyên khung giờ/ngày/thứ tự) và xuất `StopAdaptationRequest` khớp API `TASK-307`.
  - `dal.py` (`AgentCheckpointDAL`), `persistence.py` (`AgentPlanPersistenceService`), `backend/app/worker.py` (`AgentWorkerRuntime`) & `backend/app/api/v1/ai.py` (`GET /api/v1/ai/chat/stream`): Tích hợp đầy đủ chu trình khép kín `plans.py` (`macro-lock`, `final-lock`, `suggest`) / `chat.py` -> Redis Streams -> `AgentCheckpointDAL` -> `TwoPhaseStateMachine` -> `AgentPlanPersistenceService` (`core.plans`, `core.plan_stops`, `PlanService.adapt_stop_on_trip`, `core.chat_messages`) -> `MetricsLogger` -> Redis Pub/Sub (`plan:updated` / `chat:message`) và SSE streaming token qua `LLMModelAbstraction.stream_text()`.

---

## 🛡️ 2. Hàng Rào Chống Ảo Giác 4 Tầng (Four-Tier Grounding Pipeline)

Để đảm bảo **0% địa điểm ảo** và giải quyết triệt để vấn đề "bịa đặt thông tin" của mô hình ngôn ngữ lớn, TripMate AI bắt buộc mọi địa điểm xuất xưởng phải vượt qua 4 tầng rào chắn:

```mermaid
flowchart LR
    T1["Tier 1: Strict Schema<br/>• Pydantic Schema cố định<br/>• Loại bỏ text tự do lan man"] --> T2["Tier 2: Live Map & Hotel Check<br/>• Maps, Search, Hotels & Stays<br/>• Xác thực Place ID, giá & giờ mở cửa"]
    T2 --> T3["Tier 3: Distance Guard<br/>• Gom cụm Haversine & Routing<br/>• Bán kính <= 2.5km, di chuyển <= 20p"]
    T3 --> T4["Tier 4: Candidate Venues Voting<br/>• Hiện các ứng viên đạt chuẩn<br/>• Vote chọn & Mở khóa tuần tự"]

    style T1 fill:#f7f9fc,stroke:#12305c,stroke-width:1.5px;
    style T2 fill:#f7f9fc,stroke:#12305c,stroke-width:1.5px;
    style T3 fill:#f7f9fc,stroke:#12305c,stroke-width:1.5px;
    style T4 fill:#e2f4f4,stroke:#186c8e,stroke-width:2px;
```

### Chi tiết 4 tầng bảo vệ:
1. **Tier 1 (Strict Schema — Ép Khuôn Thuộc Tính Cho SQL Truyền Thống)**:
   - **Nguyên lý cốt lõi**: Vì hệ thống lưu trữ trên CSDL quan hệ SQL truyền thống (PostgreSQL) thay vì NoSQL, mọi đầu ra của AI bắt buộc phải được **ép (force) về chung một định dạng cố định** với đầy đủ các thuộc tính bắt buộc. Tuyệt đối không chấp nhận dữ liệu thiếu trường hay kiểu dữ liệu bất định.
   - Sử dụng OpenAI / DeepSeek Structured Outputs (`response_format={"type": "json_object"}` hoặc Tool Calling `strict=True`) và Pydantic v2 Schema (`PlaceStopDTO`, `POIItem`).
   - Mọi điểm dừng bắt buộc phải có đủ 100% các trường: ngày tháng (`stop_date`), thời gian cụ thể (`start_time`, `end_time`), tên địa điểm (`place_name`), mã định danh Google Place ID (`place_ref_id`), tọa độ GPS (`lat`, `lng`), mức giá ước tính (`estimated_cost`), phương thức di chuyển (`transport_mode`), chi phí di chuyển (`transit_cost`) và danh sách món ăn gợi ý (`recommended_dishes`). Bất kỳ đầu ra nào vi phạm schema sẽ bị Pydantic v2 chặn lại và ép LLM format lại ngay lập tức.
2. **Tier 2 (Live Map & Hotel Check)**: Xác thực chéo từng địa điểm và khách sạn qua hệ sinh thái API đối tác:
   - **Bản đồ & Điểm tham quan**: Google Maps (Google Places API New), Google Search, TripAdvisor, OpenStreetMap.
   - **Khách sạn & Nơi lưu trú**: Google Hotels, Airbnb, Trip.com, Hotels.com, Trivago, Expedia.
   - Bắt buộc kiểm tra tọa độ GPS có thật, cờ `open_now`, giá phòng theo thời gian thực và đối chiếu giờ đóng/mở cửa với khung giờ dự kiến ghé thăm (triển khai tại `backend/app/ai_agents/grounding/map_verifier.py` với `MapVerifierService`, `OSMNominatimClient`, `evaluate_opening_hours()` và tool `verify_place_on_map`).
3. **Tier 3 (Distance Guard — Gom Cụm Thông Minh)**:
   - Sử dụng công thức khoảng cách Haversine:
     $$d = 2r \arcsin\left(\sqrt{\sin^2\left(\frac{\Delta \phi}{2}\right) + \cos(\phi_1)\cos(\phi_2)\sin^2\left(\frac{\Delta \lambda}{2}\right)}\right)$$
   - Kết hợp định tuyến khoảng cách thực tế: Các điểm dừng trong cùng nửa ngày bắt buộc phải nằm trong bán kính **$2.0$--$2.5$\,km** và thời gian di chuyển **$\le 20$\,phút**. Loại bỏ hoàn toàn lộ trình ziczac qua lại giữa các quận xa nhau (triển khai tại `backend/app/ai_agents/grounding/geo_clustering.py` với `GeoClusteringService`, `optimize_route_order()`, `validate_itinerary_distances()` và tool `evaluate_distance_guard`).
4. **Tier 4 (Candidate Venues Multi-Choice Voting & Progressive Unlock — Mở Thẻ Trạm Hiện Đồng Thời Ứng Viên & Vote Trực Tiếp)**:
   - **Đặt quyền quyết định vào tay người dùng**: Khi mở thẻ trạm, hệ thống không chỉ đưa ra 1 điểm duy nhất mà **hiển thị trực tiếp danh sách tất cả các ứng viên có mức độ phù hợp đạt chuẩn** cùng lúc (vượt qua bộ lọc: cùng phân khúc ngân sách, đúng phong cách/khẩu vị và cự ly $\le 2.5\text{km}$). Số lượng ứng viên mang tính động theo thực tế các địa điểm đạt chuẩn matching score.
   - **Biểu quyết trực tiếp và minh bạch**:
     - Từng thành viên trong phòng có thể xem chi tiết từng ứng viên (hình ảnh thật, giá phòng/món ăn, đánh giá thực tế) và bấm **[Bỏ Phiếu]** cho ứng viên mình thích nhất, hoặc tự do chuyển đổi lá phiếu sang ứng viên khác.
     - Số phiếu bầu và avatar của từng thành viên được hiển thị realtime ngay trên thẻ của mỗi ứng viên.
   - **Tự động chốt trạm khi đạt Quorum & Mở khóa tuần tự (Progressive Unlock)**:
     - Khi một ứng viên đạt đủ số phiếu đồng thuận của nhóm (Quorum $\ge 60\% - 70\%$, ví dụ 2/3 thành viên), hệ thống tự động xác nhận ứng viên đó là điểm dừng chính thức (`stop_status = 'SELECTED_AFTER_VOTE'`).
     - Hệ thống lập tức tự động mở khóa trạm dừng kế tiếp kèm danh sách ứng viên mới để nhóm tiếp tục biểu quyết tuần tự từng trạm cho đến khi hoàn thiện toàn bộ lịch trình.
   - **Thích ứng linh hoạt khi đi thực tế**: Trường hợp gặp biến cố (trời mưa, quán đóng cửa), hệ thống dễ dàng kích hoạt ứng viên trong nhà thay thế với `stop_status = 'ADAPTED_ON_TRIP'`, trỏ `replaced_by_stop_id` bảo tồn trọn vẹn lịch sử.

---

## 🔄 3. Lớp Trừu Tượng Hóa Mô Hình (Model Abstraction Layer)

Để loại bỏ rủi ro phụ thuộc vào một nhà cung cấp duy nhất (Vendor Lock-in) và tránh các lớp bọc "hộp đen" nặng bộ nhớ, toàn bộ logic gọi AI đều sử dụng trực tiếp **`openai.AsyncOpenAI`** thông qua lớp trừu tượng hóa hoán đổi `base_url` và `api_key`, đồng thời ghi nhận trực tiếp `response.usage` vào bảng `core.agent_logs`:

```python
from openai import APIConnectionError, APITimeoutError, AsyncOpenAI, RateLimitError

class LLMModelAbstraction:
    """Lớp trừu tượng hóa LLM thuần OpenAI SDK hỗ trợ fallback đa nhà cung cấp."""

    PROVIDERS = [
        {
            "name": "deepseek",
            "model": "deepseek-v4",
            "base_url": "https://api.deepseek.com/v1",
            "api_key_env": "DEEPSEEK_API_KEY",
        },
        {
            "name": "openai",
            "model": "gpt-4o",
            "base_url": None,  # Default OpenAI endpoint
            "api_key_env": "OPENAI_API_KEY",
        },
        {
            "name": "gemini",
            "model": "gemini-1.5-pro",
            "base_url": "https://generativelanguage.googleapis.com/v1beta/openai/",
            "api_key_env": "GOOGLE_API_KEY",
        },
    ]

    async def generate_response(
        self,
        messages: list[dict],
        tools: list[dict] | None = None,
        response_format: dict | None = None,
    ):
        for provider in self.PROVIDERS:
            client = AsyncOpenAI(
                api_key=self._get_key(provider["api_key_env"]),
                base_url=provider["base_url"],
            )
            try:
                response = await client.chat.completions.create(
                    model=provider["model"],
                    messages=messages,
                    tools=tools,
                    response_format=response_format,
                )
                # Ghi nhận trực tiếp response.usage (prompt_tokens, completion_tokens) vào AgentLog
                return response
            except (RateLimitError, APITimeoutError, APIConnectionError) as exc:
                logger.warning(f"{provider['model']} gặp sự cố ({exc}). Chuyển sang fallback...")
        raise AllProvidersFailedError("Không thể kết nối tới bất kỳ nhà cung cấp LLM nào.")
```

---

## 💾 4. Quản Lý Trạng Thái & Checkpoint (Typed State Persistence)

Trạng thái của Two-Phase State Machine được định nghĩa chặt chẽ bằng Pydantic / `TypedDict` (`AgentState`) và lưu trữ bền bỉ dưới dạng JSONB snapshot trong bảng `checkpoints.agent_checkpoints` của Supabase PostgreSQL thông qua SQLAlchemy 2.0 Async DAL (`backend/app/ai_agents/dal.py`), tương thích hoàn toàn với Supavisor Pooler port 6543 (Transaction Mode):

```python
from typing import TypedDict, Optional, List
from pydantic import BaseModel

class RecommendedDishItem(BaseModel):
    dish_name: str             # Tên món ăn (ví dụ: Bánh xèo tôm nhảy, Mì Quảng ếch)
    estimated_price: float     # Giá ước tính / phần (VNĐ)
    tags: List[str]            # ["Đặc sản", "Ăn chay được", "Không cay", "Hải sản"]
    dietary_match: bool = True # Khớp với sở thích/dị ứng của các thành viên trong nhóm

class PlaceStopDTO(BaseModel):
    day_number: int            # Ngày thứ mấy trong hành trình (1, 2, 3...)
    stop_date: str             # Ngày cụ thể (YYYY-MM-DD)
    time_slot: str             # MORNING | AFTERNOON | EVENING
    order_index: int           # Thứ tự điểm dừng trong ngày (1, 2, 3...)
    start_time: str            # Thời gian bắt đầu (ISO 8601)
    end_time: str              # Thời gian kết thúc (ISO 8601)
    duration_minutes: int      # Thời lượng dừng chân (phút)
    place_name: str
    place_ref_id: str          # Google Place ID thật 100%
    address: str
    category: str              # RESTAURANT | CAFE | ATTRACTION | HOTEL | ENTERTAINMENT
    lat: float
    lng: float
    price_level: int = 1       # Google Places Price Level: 0 (Free), 1 ($), 2 ($$), 3 ($$$), 4 ($$$$)
    estimated_cost: float      # Chi phí ước tính cho cả nhóm (VNĐ)
    cost_per_person: float     # Chi phí ước tính trên đầu người (VNĐ)
    
    # Thuộc tính di chuyển bắt buộc
    transport_mode: str = "TAXI_GRAB" # WALKING | MOTORBIKE | TAXI_GRAB | CAR | BUS | TRAIN | FLIGHT | BOAT
    transit_duration_minutes: Optional[int] = 15
    transit_distance_km: Optional[float] = 2.0
    transit_cost: float = 0.0  # Chi phí di chuyển từ điểm trước tới điểm này (VNĐ)

    # Gợi ý món ăn trong quán theo ý kiến thành viên nhóm
    recommended_dishes: List[RecommendedDishItem] = []
    
    # 2 địa điểm dự phòng cùng phân khúc giá cho 1-click swap
    backup_options: List[dict]

class TransitInfoDTO(BaseModel):
    is_prebooked: bool = False             # Đã tự mua vé chặng dài trước chưa (True: bỏ qua khỏi trần tối ưu)
    transit_mode: str = "FLIGHT"           # "FLIGHT" (Vé máy bay) | "TRAIN" (Tàu hỏa) | "INTERCITY_BUS" (Xe khách) | "NONE"
    carrier_hint: Optional[str] = None     # Vietjet Air, Vietnam Airlines, Bamboo Airways, 12Go Asia, VNR
    origin_city: Optional[str] = None      # Thành phố xuất phát (HAN, SGN...)
    destination_city: Optional[str] = None # Điểm đến (DAD, PQC, BKK...)
    roundtrip_cost_per_person: float = 0   # Giá vé khứ hồi ước tính / người (VNĐ)
    total_transit_cost: float = 0          # Tổng tiền vé máy bay/tàu toàn đoàn (VNĐ)

class BudgetBreakdownDTO(BaseModel):
    total_budget: float                    # Tổng ngân sách toàn bộ chuyến đi (VNĐ)
    is_transit_prebooked: bool = False     # True nếu nhóm đã có vé máy bay/tàu từ trước
    intercity_transit_budget: float        # Quỹ vé máy bay/tàu liên tỉnh khứ hồi (25-35% nếu chưa book)
    land_budget: float                     # Ngân sách chi tiêu trên bộ tại điểm đến (= total_budget - intercity_transit)
    accommodation_budget: float            # Quỹ lưu trú khách sạn/homestay (30-35% của land_budget)
    dining_budget: float                   # Quỹ ẩm thực sáng, trưa, tối, cafe (30-35% của land_budget)
    attraction_budget: float               # Quỹ vé tham quan, trải nghiệm Klook (15-20% của land_budget)
    local_transport_budget: float          # Quỹ đi lại nội thành & đưa đón sân bay (8-12% của land_budget)
    contingency_buffer: float              # Quỹ dự phòng trượt giá phát sinh (5-10% của land_budget)

class AgentState(TypedDict):
    event_id: str
    phase: str                  # "MACRO_PLANNING" | "MICRO_CURATION" | "FINALIZED"
    macro_locked: bool          # True khi Host đã bấm Consensus 1
    final_locked: bool          # True khi Host đã bấm Consensus 2
    scope: str                  # "DAY_HANGOUT" | "VACATION"
    group_size: int             # Số lượng thành viên trong đoàn
    budget_tier: str            # "BUDGET" | "MODERATE" | "LUXURY"
    transit_info: dict          # Dữ liệu vé máy bay / tàu xe liên tỉnh (TransitInfoDTO)
    budget_breakdown: dict      # Kế hoạch phân bổ chi tiêu chi tiết (BudgetBreakdownDTO)
    running_cost: float         # Tổng chi phí đã phân bổ các điểm dừng hiện tại
    daily_themes: List[dict]    # Khung chương trình vĩ mô từng ngày
    plan_stops: List[dict]      # Danh sách điểm dừng chi tiết đã qua 4-Tier Grounding
    user_desires: dict          # Ngân sách, khẩu vị, ngày đi, sở thích
    dietary_preferences: dict   # Tổng hợp sở thích ăn uống của toàn bộ thành viên nhóm (ăn chay, dị ứng, kiêng cay...)
    messages: List[dict]        # Lịch sử hội thoại trong phòng


```

### Cơ chế khôi phục phiên tự động (Fault Recovery):
- Tại mỗi bước chuyển pha hoặc sau mỗi sự kiện chat/vote, `AgentCheckpointDAL` ghi nhận snapshot JSONB mới nhất của `AgentState` gắn liền với `event_id` vào bảng `checkpoints.agent_checkpoints`.
- Nếu container AI Worker trên Render bị restart hoặc đứt kết nối mạng giữa chừng, tiến trình worker mới chỉ cần đọc checkpoint từ PostgreSQL qua Data Access Layer (DAL) là có thể tiếp tục xử lý chính xác tác vụ mà không làm mất bất kỳ dữ liệu nào của phòng.

---

## 🏨 5. Tầng Bộ Chuyển Đổi Dịch Vụ Du Lịch & Khách Sạn (Travel Provider Adapter Pattern)

Để dễ dàng mở rộng và tích hợp đồng thời nhiều nhà cung cấp khách sạn và địa điểm (**Google Maps, Google Search, Google Hotels, TripAdvisor, Airbnb, Trip.com, Hotels.com, Trivago, Expedia**), hệ thống áp dụng **Adapter & Strategy Pattern** với lớp cơ sở trừu tượng:

```python
from abc import ABC, abstractmethod
from typing import List, Optional
from pydantic import BaseModel

class AccommodationItem(BaseModel):
    provider_name: str         # "google_hotels" | "airbnb" | "trip_com" | "hotels_com" | "trivago" | "expedia"
    name: str
    price_per_night: float
    currency: str = "VND"
    rating: float
    review_count: int
    lat: float
    lng: float
    booking_url: str
    amenities: List[str]

class TransitTicketItem(BaseModel):
    provider_name: str         # "12go_asia" | "flight_aggregator" | "vnr"
    transit_mode: str          # "FLIGHT" | "TRAIN" | "INTERCITY_BUS"
    carrier_name: str          # "Vietjet Air" | "Vietnam Airlines" | "Bamboo Airways" | "Phuong Trang"
    origin: str                # Mã sân bay/ga đi (HAN, SGN...)
    destination: str           # Mã sân bay/ga đến (DAD, PQC, BKK...)
    departure_time: str
    arrival_time: str
    price_per_person: float    # Giá vé 1 chiều / người (VNĐ)
    roundtrip_price: float     # Giá vé khứ hồi ước tính / người (VNĐ)
    currency: str = "VND"
    booking_url: str

class BaseTravelProvider(ABC):
    """Interface cơ sở cho mọi Travel, Transit & Lodging Adapter."""
    
    @abstractmethod
    async def search_accommodations(
        self, destination: str, checkin: str, checkout: str, guests: int, budget_tier: str
    ) -> List[AccommodationItem]:
        """Tìm kiếm nơi lưu trú theo các tiêu chí chuẩn hóa."""
        pass

    @abstractmethod
    async def search_pois(
        self, lat: float, lng: float, radius_km: float, category: str
    ) -> List[dict]:
        """Tìm kiếm điểm tham quan, ăn uống theo vị trí địa lý."""
        pass

    @abstractmethod
    async def search_intercity_transit(
        self, origin: str, destination: str, departure_date: str, return_date: str, guests: int, transit_mode: str
    ) -> List[TransitTicketItem]:
        """Tra cứu vé máy bay, tàu hỏa hoặc xe khách liên tỉnh khứ hồi."""
        pass
```

### Các lớp chuyển đổi cụ thể (Concrete Adapters):
1. **GoogleMapsProvider & GoogleHotelsProvider**: Xác thực Place ID, tọa độ chính xác và giá phòng niêm yết trên Google Travel.
2. **TripAdvisorProvider**: Lấy thông tin xếp hạng uy tín và đánh giá xác thực từ cộng đồng du lịch.
3. **AirbnbProvider**: Tìm kiếm căn hộ, homestay và villa theo nhóm đông người.
4. **TripComProvider, HotelsDotComProvider, TrivagoProvider, ExpediaProvider**: So sánh giá phòng theo thời gian thực và lấy link đặt phòng đối tác tốt nhất.
5. **TransitProvider (12Go Asia & Flight Aggregators)**: Tra cứu lịch trình và giá vé máy bay (Vietjet, Vietnam Airlines, Bamboo), tàu hỏa VNR và xe khách liên tỉnh chất lượng cao.


### Lợi ích thiết kế (Design Benefits):
- **Dễ Maintain**: Mỗi provider được cô lập trong 1 file riêng (`app/adapters/providers/<provider_name>.py`). Lỗi từ 1 API không làm sụp đổ các provider khác.
- **Dễ Dev (High DX)**: Developer mới chỉ cần kế thừa `BaseTravelProvider` và hiện thực 2 hàm trừu tượng để cắm thêm bất kỳ dịch vụ du lịch mới nào.
- **Dễ Hiểu**: Cấu trúc rõ ràng, interface chuẩn mực, kết hợp PyBreaker và Redis Caching trong suốt.

---

## 💰 6. Hệ Thống Lập Kế Hoạch & Cân Đối Chi Tiêu Thông Minh (Intelligent Budget & Price Balancing Engine)

Để giải quyết bài toán mâu thuẫn tài chính nan giải trong nhóm du lịch ("người muốn tiết kiệm, người thích sang chảnh", và gánh nặng chi phí vé máy bay/di chuyển liên tỉnh), AI Agent DeepSeek-V4 được trang bị động cơ **quản trị và cân đối ngân sách thông minh (Intelligent Budget Balancing Engine)** hoạt động xuyên suốt từ Pha 1 đến Pha 2:

```mermaid
flowchart TD
    subgraph S_IN ["1. Tiếp Nhận Ngân Sách & Nhu Cầu Di Chuyển"]
        IN1["User Input: Chat hoặc Modal Room<br/>• Tổng budget hoặc Budget/người<br/>• Điểm đi, Điểm đến, Số người, Số ngày"]
        TRANSIT_CHECK{"Đã có vé máy bay / tàu xe?<br/>(is_transit_prebooked?)"}
        TIER["Phân Tầng Ngân Sách (Budget Tier)<br/>• BUDGET: 300k - 600k/người/ngày<br/>• MODERATE: 700k - 1.5M/người/ngày<br/>• LUXURY: > 2.0M/người/ngày"]
    end

    subgraph S_TRANSIT ["2. Bóc Tách Vé Máy Bay & Ngân Sách Trên Bộ (Land Budget)"]
        BOOKED["Đã Mua Trước: Fixed Cost = 0<br/>Land Budget = 100% Tổng Budget"]
        UNBOOKED["Chưa Mua: Gọi Transit Adapter<br/>• 12Go Asia / Flight Aggregators<br/>• Dự toán vé máy bay khứ hồi (25-35%)<br/>• Land Budget = Total - Flight Cost"]
    end

    subgraph S_ALLOC ["3. Kế Hoạch Phân Bổ Chi Tiêu Trên Bộ (Land Allocation Matrix)"]
        MATRIX["Ma Trận Tỷ Trọng Danh Mục Phí<br/>• Lưu trú: 30-35% | Ẩm thực: 30-35%<br/>• Hoạt động: 15-20% | Nội địa & Sân bay: 8-12%<br/>• Quỹ dự phòng: 5-10%"]
        BREAKDOWN["BudgetBreakdownDTO<br/>Sinh hạn mức trần cho từng danh mục & từng bữa ăn"]
    end

    subgraph S_SELECT ["4. Tuyển Chọn & Cân Đối Động (Dynamic Balancing & Venue Selection)"]
        FILTER["Lọc Quán & Điểm theo Price Level<br/>• Google Places API price_level 1-4<br/>• TripAdvisor menu check & reviews"]
        LOCAL_TRANSIT["Ước Tính Cước Grab / Thuê Xe Máy<br/>• Haversine distance x Đơn giá cước<br/>• Đưa đón sân bay 2 chiều"]
        CHECK{"Kiểm tra Trần Ngân Sách<br/>Running Cost <= Total Budget?"}
        COMPENSATE["Cơ Chế Bù Trừ Đối Nghịch (Trade-off)<br/>• Vé máy bay đắt/Ăn tối sang ➔ Điểm ngắm cảnh Free<br/>• Homestay/Vé rẻ ➔ Dồn ngân sách cho ẩm thực"]
        PARITY["1-Click Swap Parity<br/>Chuẩn bị 2 backup stops cùng phân khúc giá"]
    end

    IN1 --> TRANSIT_CHECK
    TRANSIT_CHECK -- "Đã mua vé" --> BOOKED
    TRANSIT_CHECK -- "Chưa mua vé" --> UNBOOKED
    BOOKED --> TIER
    UNBOOKED --> TIER
    TIER --> MATRIX
    MATRIX --> BREAKDOWN
    BREAKDOWN --> FILTER
    FILTER --> LOCAL_TRANSIT
    LOCAL_TRANSIT --> CHECK
    CHECK -- "Vượt trần (> 5%)" --> COMPENSATE
    COMPENSATE --> FILTER
    CHECK -- "Hợp lệ" --> PARITY

    style S_IN fill:#f0f4f8,stroke:#12305c,stroke-width:1.5px;
    style S_TRANSIT fill:#fef3c7,stroke:#b45309,stroke-width:1.5px;
    style S_ALLOC fill:#e2f4f4,stroke:#186c8e,stroke-width:1.5px;
    style S_SELECT fill:#f7f9fc,stroke:#2e7d32,stroke-width:1.5px;
```

---

### 6.1. Thu Thập & Mô Hình Hóa Tổng Ngân Sách (Total Budget & Group Modeling)

Hệ thống trích xuất thông tin tài chính từ tin nhắn phòng chat (Pha 1) hoặc thiết lập ban đầu của Host:
- **Trường dữ liệu cốt lõi**:
  - `total_budget` (VNĐ): Tổng ngân sách dự kiến của cả nhóm.
  - `group_size`: Số thành viên chính thức trong phòng.
  - `duration_days`: Thời gian diễn ra chuyến đi ($N$ ngày).
  - `is_transit_prebooked`: Cờ xác định nhóm đã tự mua vé máy bay/tàu xe từ trước hay chưa.
  - `transit_mode`: Loại hình phương tiện đường dài (`FLIGHT`, `TRAIN`, `INTERCITY_BUS`, `NONE`).

- **Công thức tính Ngân Sách Trên Bộ Thực Tế (Land Budget)**:
  $$\text{LandBudget} = \text{TotalBudget} - \text{IntercityTransitCost}$$
  - *Nếu đã tự mua vé (`is_transit_prebooked = True`)*: $\text{IntercityTransitCost} = 0 \implies \text{LandBudget} = \text{TotalBudget}$.
  - *Nếu chưa mua vé (`is_transit_prebooked = False`)*: AI truy vấn qua Transit Adapter (12Go Asia / Flight Aggregators) để dự toán chi phí vé khứ hồi cho đoàn, khóa riêng khoản này và chỉ phân bổ phần $\text{LandBudget}$ còn lại.

- **Công thức chuẩn hóa bình quân ngày/người trên bộ**:
  $$Budget_{\text{daily\_land\_per\_person}} = \frac{\text{LandBudget}}{\text{group\_size} \times \text{duration\_days}}$$

- **Bảng phân tầng ngân sách chuẩn (Budget Tiers Taxonomy)**:

| Phân khúc (`budget_tier`) | Ngân sách/người/ngày (VNĐ) | Chuyến 3N2Đ tiêu biểu/người | Phong cách trải nghiệm | Nơi lưu trú & Ẩm thực chủ đạo |
|---|:---:|:---:|---|---|
| **`BUDGET`** (Tiết kiệm) | $300.000$ -- $600.000$ | $1.200.000$ -- $2.000.000$ | Du lịch phượt, khám phá văn hóa bản địa, tối ưu chi phí | Homestay dorm, hostel, quán ăn bình dân đường phố, cafe vỉa hè |
| **`MODERATE`** (Tiêu chuẩn) | $700.000$ -- $1.500.000$ | $2.500.000$ -- $5.000.000$ | Thoải mái, cân bằng nghỉ ngơi và trải nghiệm, phổ biến nhất ($75\%$) | Khách sạn 3 sao, căn hộ Airbnb, quán ăn đặc sản nổi tiếng, cafe view đẹp |
| **`LUXURY`** (Cao cấp) | $> 2.000.000$ | $> 7.000.000$ | Nghỉ dưỡng cao cấp, thư giãn, ẩm thực tinh hoa | Resort 4-5 sao, villa riêng biệt, nhà hàng hải sản tươi sống, fine dining |

---

### 6.2. Kế Hoạch Chi Tiêu & Ma Trận Phân Bổ Danh Mục Phí (Spending Plan Allocation Matrix)

Để tránh tình trạng "vung tay quá trán" trong những ngày đầu dẫn đến thiếu hụt chi phí về sau, AI Agent chia nhỏ tổng ngân sách thành **2 tầng phí rõ rệt**:

#### Tầng 1: Chi phí Di chuyển Đường dài / Liên tỉnh (Intercity Transit)
- **Vé máy bay khứ hồi (Flights)**: Thường chiếm **$25$--$35\%$ tổng ngân sách** cho các chặng bay nội địa phổ biến (Hà Nội/Sài Gòn $\leftrightarrow$ Đà Nẵng, Phú Quốc, Nha Trang, Đà Lạt) hoặc Đông Nam Á (Bangkok, Singapore).
- **Vé tàu hỏa (VNR) / Xe khách Limousine (12Go Asia)**: Thường chiếm **$10$--$18\%$ tổng ngân sách** cho các chặng cự ly trung bình ($< 400$\,km: Sài Gòn $\leftrightarrow$ Vũng Tàu/Đà Lạt, Hà Nội $\leftrightarrow$ Sapa/Hạ Long).

#### Tầng 2: Chi phí Tại Điểm Đến (Land Budget Breakdown)
1. **`ACCOMMODATION` (Phí lưu trú)**: Tiền thuê khách sạn, homestay, villa (chia đều theo đêm).
2. **`DINING` (Phí ẩm thực)**: Ăn sáng, ăn trưa, ăn tối, cafe và thức uống thư giãn.
3. **`ATTRACTION` (Phí vé tham quan & Trải nghiệm)**: Vé vào cổng khu du lịch, cáp treo, vé bảo tàng, workshop, tour chèo SUP.
4. **`LOCAL_TRANSPORT` (Phí di chuyển nội thành & Sân bay)**: Xe đưa đón sân bay 2 chiều, thuê xe máy ($120.000$--$180.000$\,đ/xe/ngày), taxi / Grab giữa các cụm địa điểm.
5. **`CONTINGENCY` (Quỹ dự phòng phát sinh)**: Quỹ phòng ngừa rủi ro trượt giá, mua sắm lặt vặt, phụ phí dịch vụ ($5$--$10\%$).

#### Bảng ma trận tỷ trọng phân bổ khoa học:

| Hạng mục chi phí | Vacation — Chưa có vé máy bay/tàu | Vacation — Đã có vé máy bay trước (Land Only) | Day Hangout (Đi chơi trong ngày) | Cơ chế tính toán của AI Agent |
|---|:---:|:---:|:---:|---|
| ✈️ **Vé máy bay/Tàu xe chặng dài** | **$28$--$32\%$** *(Tổng)* | Đã thanh toán riêng ($0\%$) | $0\%$ | Báo giá thời gian thực từ 12Go Asia / Flight Aggregators |
| 🏨 **Lưu trú (Accommodation)** | **$22$--$25\%$** *(Tổng)* | **$30$--$35\%$** *(Land)* | $0\%$ | Giá niêm yết đêm $\times$ số phòng cần thuê qua Travel Adapters |
| 🍽️ **Ẩm thực (Dining & Cafes)** | **$22$--$25\%$** *(Tổng)* | **$30$--$35\%$** *(Land)* | **$50$--$55\%$** | Sáng ($10\%$), Trưa ($35\%$), Tối ($40\%$), Cafe ($15\%$) |
| 🎟️ **Hoạt động & Vé (Attractions)** | **$10$--$14\%$** *(Tổng)* | **$15$--$20\%$** *(Land)* | **$30$--$35\%$** | Bám sát giá vé cố định từ đối tác Klook / Google Places |
| 🚗 **Di chuyển nội thành & Sân bay** | **$6$--$8\%$** *(Tổng)* | **$8$--$12\%$** *(Land)* | **$10\%$** | Đưa đón sân bay + cước Grab/xe máy tính theo km Haversine |
| 🛡️ **Quỹ dự phòng (Contingency)** | **$5\%$** *(Tổng)* | **$5$--$10\%$** *(Land)* | **$5\%$** | Khóa cố định, không được phân bổ vào các điểm dừng cố định |

---

### 6.3. Cơ Chế AI Agent Nhận Biết & Cân Đối Chi Tiêu Động (Dynamic Budget Balancing & Trade-offs)

Khi thực thi ở Pha 2 (**Micro Curation State**), Agent liên tục giám sát và thực thi 4 nguyên lý cân đối:

#### 1. Nguyên lý Giám sát Cộng dồn Toàn diện (Total Running Cost Monitoring)
Agent duy trì biến trạng thái `running_cost` trong `AgentState`. Tại mỗi bước xếp điểm dừng, Agent kiểm tra điều kiện an toàn:
$$\text{running\_cost} = \text{IntercityTransitCost} + \text{AirportTransferCost} + \sum_{i=1}^{k} \text{estimated\_cost}(Stop_i) + \sum_{j=1}^{m} \text{TransitHopCost}_j \le \text{TotalBudget} \times (1 - \text{ContingencyRate})$$

#### 2. Tính Toán Chi Phí Di Chuyển Nội Thành Tự Động (Automated Local Transit Estimation)
Agent không để sót chi phí đi lại cục bộ tại điểm đến:
- **Đưa đón sân bay (Airport Transfer)**: Nếu đoàn bay đến sân bay (ví dụ sân bay Đà Nẵng về Hội An $\approx 30$\,km; sân bay Cam Ranh về Nha Trang $\approx 35$\,km), Agent tự động lập ngân sách đưa đón 2 chiều (xe 7 chỗ hoặc 16 chỗ hợp đồng, $\approx 300.000$ -- $500.000$\,đ/chuyến).
- **Di chuyển giữa các cụm điểm dừng (Inter-stop Hops)**: Với mỗi 2 điểm dừng liên tiếp có khoảng cách Haversine $d$, Agent tính cước di chuyển ước tính:
  $$\text{HopCost} = \begin{cases}
  \frac{\text{DailyBikeRental} \times \lceil group\_size / 2 \rceil}{StopsCount} & \text{nếu đoàn chọn thuê xe máy} \\
  \text{GrabBaseRate} + d \times \text{PerKmRate} & \text{nếu đoàn chọn GrabCar / Taxi}
  \end{cases}$$
- **Tối ưu quy mô nhóm (Group Size Multiplier)**: Nếu đoàn $\ge 4$ người, Agent tự động gợi ý đi chung xe GrabCar 7 chỗ hoặc thuê ô tô trọn gói có tài xế thay vì thuê nhiều xe máy lẻ, vừa an toàn vừa tiết kiệm $20\%$ chi phí đi lại.

#### 3. Cơ Chế Bù Trừ Đối Nghịch Thông Minh (Dynamic Trade-off Compensation)
Agent phản ứng linh hoạt trước các biến động giá thực tế:
- **Biến động giá vé máy bay**: Nếu nhóm đi vào mùa cao điểm du lịch khiến giá vé máy bay tăng thêm $30\%$, Agent chủ động đề xuất: *"Giá vé máy bay đang ở mức cao (1.800.000 đ/người khứ hồi). Agent đã tự động điều chỉnh phân khúc khách sạn từ 4 sao sang 3 sao tiện nghi và tăng cường các điểm tham quan bãi biển/phố cổ miễn phí để đảm bảo tổng chi phí không vượt ngân sách!"*
- **Bữa ăn sang chảnh (Fine Dining Trade-off)**: Khi người dùng yêu cầu bữa tối hải sản cao cấp vượt hạn mức bữa ăn ($\Delta_{\text{excess}}$), Agent cân đối bằng cách chuyển điểm tham quan buổi chiều sang **địa điểm miễn phí vé** (Cầu Rồng, Bán đảo Sơn Trà, Bãi biển Mỹ Khê) và chọn quán cafe bình dân view đẹp.
- **Tiết kiệm nơi ở/vé máy bay rẻ**: Nếu săn được vé máy bay 0đ hoặc ở homestay giá tốt, Agent thực hiện tái phân bổ thặng dư (`slack_redistribution`) sang nâng cấp bữa tiệc BBQ hải sản đêm hoặc mua vé tham quan Sun World / Bà Nà Hills.

#### 4. Cảnh Báo Bội Chi Chủ Động (Proactive Over-budget Warning)
Nếu tổng chi phí các điểm dừng được chọn vượt quá trần cho phép ($> 105\%$ tổng budget), Agent không âm thầm chấp nhận mà đưa ra gợi ý điều chỉnh cụ thể vào luồng chat phòng kèm phương án 1-Click Swap xuống quán tương đương thuộc phân khúc thấp hơn.

---

### 6.4. Cơ Chế Tuyển Chọn Quán Ăn & Địa Điểm Theo Mức Giá (Venue Selection by Price Level)

Để đảm bảo giá tiền quán ăn đề xuất khớp tuyệt đối với túi tiền của nhóm, Agent kết hợp mã phân hạng giá từ **Google Places API New** và thông tin kiểm chứng thực tế:

#### Bản đồ ánh xạ phân khúc giá (Price Level Mapping):

| Google Places `price_level` | Biểu tượng | Khoảng giá ước tính / người / bữa | Loại hình quán & Trải nghiệm thực tế | Ví dụ tiêu biểu (Việt Nam) |
|:---:|:---:|:---:|---|---|
| **0** | `Free` | $0$\,VNĐ | Điểm công cộng, công viên, quảng trường, bãi biển | Cầu Sông Hàn, Phố đi bộ, Hồ Gươm |
| **1** | `$` *(Inexpensive)* | $30.000$ -- $80.000$\,VNĐ | Quán ăn đường phố, đặc sản bình dân, tiệm bánh mì, cafe cóc | Bún bò gánh, Cơm tấm, Bánh xèo bà Dưỡng, Cafe vợt |
| **2** | `$$` *(Moderate)* | $90.000$ -- $250.000$\,VNĐ | Nhà hàng gia đình, quán nướng/lẩu phổ thông, chuỗi cafe máy lạnh | Cơm niêu, Quán nướng ngói, The Coffee House, Phê La |
| **3** | `$$$` *(Expensive)* | $260.000$ -- $600.000$\,VNĐ | Nhà hàng hải sản lớn, ẩm thực Nhật/Hàn cao cấp, rooftop bar view đẹp | Nhà hàng Cua Đỏ, Kichi Kichi / Manwah, Sky Lounge |
| **4** | `$$$$` *(Very Expensive)* | $> 600.000$\,VNĐ | Fine Dining sang trọng, Tasting menu, Buffet khách sạn 5 sao | Anan Saigon, La Maison 1888, InterContinental Buffet |

#### Quy trình 3 bước tuyển chọn quán ăn của Agent:

1. **Bước 1 — Lọc theo hạn mức bữa ăn (Budget-bounded Query)**:
   - Từ phân bổ ngân sách cho bữa ăn cụ thể (ví dụ: Bữa trưa Ngày 1 được cấp tối đa $120.000$\,đ/người), Agent truy vấn Adapter với bộ lọc `price_levels = [1, 2]`.
2. **Bước 2 — Xác thực thực tế qua Grounding (Menu & Review Extraction)**:
   - Trích xuất dữ liệu thẻ giá thực tế từ Google Search snippets và bài đánh giá TripAdvisor để xác nhận mức chi tiêu trung bình thực tế tại quán, loại trừ các quán tuy gắn mác bình dân nhưng có hiện tượng chặt chém khách du lịch.
3. **Bước 3 — Nạp danh sách ứng viên dự phòng đồng giá (Candidate Pool for Multi-Option Swap)**:
   - Với mỗi quán ăn chính (Phương án 1), Agent luôn tìm kiếm và xếp hạng sẵn một **danh sách các phương án thay thế (Phương án 2, Phương án 3,...) nằm trong bán kính $\le 1$\,km và có cùng phân khúc giá (Price Parity)**.
   - **Luân chuyển đa cấp**: Khi thành viên không thích Phương án 1, nhóm có thể đổi sang Phương án 2. Nếu tiếp tục không hài lòng với Phương án 2, nhóm tiếp tục đổi sang Phương án 3 mà **hoàn toàn không làm xáo trộn ngân sách chung** của cả chuyến đi.
   - **Cơ chế nạp thêm khi cần**: Nếu nhóm không ưng ý bất kỳ phương án nào trong danh sách có sẵn, hệ thống hỗ trợ gọi AI Agent truy vấn thêm các quán ăn mới để bổ sung vào danh sách.

---

### 6.5. Gợi Ý Món Ăn Trong Quán & Đặc Sản Vùng Miền Theo Ý Kiến Thành Viên Nhóm (In-Venue Dish Recommendations)

Đáp ứng nhận xét phản biện từ Giảng viên, AI Agent không dừng lại ở việc chỉ gợi ý tên quán ăn hay nhà hàng một cách chung chung, mà còn đào sâu vào **thực đơn bên trong quán** để phục vụ tốt nhất sở thích đa dạng của các thành viên:

1. **Khảo sát & Tổng hợp khẩu vị nhóm (`dietary_preferences`)**:
   - Khi các thành viên chat trong phòng hoặc cập nhật hồ sơ, Agent tự động ghi nhận các ràng buộc ăn uống:
     - Chế độ ăn đặc thù: Ăn chay trường, ăn chay linh hoạt, Halal, Kosher.
     - Dị ứng thực phẩm: Dị ứng tôm cua biển, dị ứng đậu phộng, không dung nạp lactose.
     - Khẩu vị & Thói quen: Không ăn cay, thích ăn ngọt, thích ẩm thực chua cay miền Trung.
2. **Gợi ý món ăn cụ thể bên trong quán (`recommended_dishes`)**:
   - Với mỗi điểm dừng là `RESTAURANT` hoặc `CAFE`, Agent trích xuất thực đơn tiêu biểu từ Google Places Reviews và TripAdvisor để đưa ra danh sách $2$--$4$ món ăn signature:
     - Tên món ăn cụ thể (ví dụ: *Bánh tráng cuốn thịt heo hai đầu da*, *Mì Quảng ếch*, *Bánh xèo tôm nhảy*).
     - Giá tiền ước tính từng món để các thành viên dễ cân đối chi tiêu cá nhân.
     - Nhãn khẩu vị (`tags`): Gắn nhãn rõ ràng món nào dành cho người ăn chay, món nào không cay cho trẻ em/người không ăn cay được, món nào là "Must-try" đặc sản bản địa.
3. **Giải đáp thắc mắc Q&A trong luồng Chat**:
   - Nếu thành viên hỏi: *"Quán Bếp Cuốn Đà Nẵng này người ăn chay có ăn được không?"*, Agent phản hồi ngay trong tin nhắn chat: *"Quán Bếp Cuốn có menu chay riêng với hơn 10 món cuốn rau củ, bánh tráng nấm và lẩu nấm chay thanh đạm, rất phù hợp cho bạn Nam trong nhóm nhé!"*.

---

## 🔍 7. Bộ Lọc Đầu Vào Cốt Lõi Tại Gateway (Input Filter Layer)

Để giải quyết triệt để vấn đề tin nhắn rác làm xao nhãng mô hình và ép buộc đầu vào của Plan phải có các thông tin chuẩn xác trước khi nạp vào AI, hệ thống thiết lập tầng **Input Filter Layer**:

```mermaid
flowchart LR
    RAW["Tin nhắn thô<br/>từ người dùng"] --> NOISE{"1. Lọc Tin Nhắn Rác<br/>(Noise Filter)"}
    NOISE -- "Tán gẫu / Spam" --> LOG["Lưu Chat thường<br/>Không gọi AI Agent"]
    NOISE -- "Yêu cầu Lập Kế Hoạch" --> CORE{"2. Kiểm Tra Thông Tin Cốt Lõi<br/>(Core Parameters Validator)"}
    CORE -- "Thiếu Location hoặc Date" --> PROMPT["Yêu cầu bổ sung Điểm đến & Khung ngày<br/>(Chặn gọi LLM)"}
    CORE -- "Đầy đủ Location & Date" --> ENRICH["Chuẩn hóa Input Context<br/>Đưa vào AI Agent Worker (OpenAI SDK)"]

    style RAW fill:#f7f9fc,stroke:#12305c,stroke-width:1.5px;
    style NOISE fill:#fff3e0,stroke:#f57c00,stroke-width:1.5px;
    style CORE fill:#e2f4f4,stroke:#186c8e,stroke-width:2px;
    style LOG fill:#e8f5e9,stroke:#2e7d32,stroke-width:1.5px;
    style PROMPT fill:#ffebee,stroke:#c62828,stroke-width:1.5px;
    style ENRICH fill:#e8f5e9,stroke:#2e7d32,stroke-width:2px;
```

### Chi tiết 2 bước lọc:
1. **Bước 1 — Lọc Tin Nhắn Rác (Spam / Chitchat Filter)**:
   - Dùng quy tắc regex kết hợp mô hình phân loại intent nhỏ gọn tại Gateway để nhận diện các tin nhắn tán gẫu ("Hello", "Đi mấy giờ thế", "Mọi người ăn gì chưa").
   - Các tin nhắn này được xử lý như tin nhắn chat thông thường (`'CHAT'`), không gửi sự kiện tới Redis Streams, giúp tiết kiệm $100\%$ chi phí token cho các đoạn hội thoại thường nhật.
2. **Bước 2 — Ép Buộc Thông Tin Cốt Lõi (Core Planning Parameters Enforcement)**:
   - Một yêu cầu lập lịch trình chỉ được coi là hợp lệ khi có **đầy đủ 2 tham số cốt lõi**:
     - **`Location / Destination` (Điểm đến)**: Xác định rõ địa danh (ví dụ: *Đà Nẵng, Phú Quốc, Đà Lạt, Hội An*).
     - **`Date / Date Range` (Thời gian đi)**: Xác định rõ ngày bắt đầu, ngày kết thúc hoặc số ngày cụ thể (ví dụ: *3 ngày 2 đêm, từ ngày 15/10 đến 17/10*).
   - Nếu người dùng nhắn: *"Lên giúp mình lịch trình đi chơi với"* (thiếu địa điểm và ngày), Gateway sẽ không gọi LLM sinh bừa bãi mà phản hồi lại ngay: *"Bạn muốn đi du lịch ở đâu và trong khoảng thời gian nào (mấy ngày) để TripMate AI lên lịch giúp bạn nhé?"*.
   - Cách làm đơn giản này ngăn ngừa hoàn toàn tình trạng AI bị ảo giác hoặc sinh lịch trình chung chung không thể lưu vào cơ sở dữ liệu quan hệ SQL.

### Triển Khai Thực Tế Tại Gateway (`TASK-404` — `InputFilterService` & `GatewayInputFilter`)
- **`backend/app/services/filter_service.py` (`InputFilterService`)**: Thực thi bộ lọc 2 bước thuần logic trả về `InputFilterResult` với 4 trạng thái `FilterDecision`:
  - `PASS_CHAT_ONLY`: Tin nhắn rác, emoji/ký tự lặp, lời chào/tán gẫu thường (`"hello"`, `"oke"`, `"Đi mấy giờ thế"`, `"Mọi người ăn gì chưa"`) không mention `@TripMate`/`@agent` và không chứa cụm kích hoạt lập lịch $\rightarrow$ lưu `chat_messages`, **tuyệt đối không đẩy `ai:tasks`**.
  - `NEEDS_CLARIFICATION`: Yêu cầu lập lịch trình (`AGENT_TRIGGER`, `PREP_FORM`, hoặc `@TripMate`/cụm *"lên lịch / lập kế hoạch"*) thiếu `Location` hoặc `Date` (hoặc `end_date < start_date`) $\rightarrow$ chặn đẩy AI Worker, trả `missing_fields` + `guidance_message` bằng tiếng Việt để hướng dẫn bổ sung.
  - `ALLOW_AGENT_QA`: Câu hỏi tư vấn / gợi ý món ăn (`AGENT_QA` hoặc `@TripMate` hỏi đáp đặc sản/món chay/quán trong nhà) $\rightarrow$ đẩy `task_type = "AGENT_QA"` vào `ai:tasks`.
  - `ALLOW_PLAN_TRIGGER`: Đầy đủ cả `Location` (từ `metadata` $\rightarrow$ văn bản $\rightarrow$ fallback `Event`) và `Date` (`start_date`/`end_date` hoặc `duration_days` như `3N2Đ`, `15/10 - 17/10`) $\rightarrow$ đẩy `task_type = "GENERATE_PLAN"` vào `ai:tasks`.
- **`backend/app/middleware/input_filter.py` (`GatewayInputFilter`, `filter_chat_input`)**: FastAPI Dependency cho `POST /api/v1/events/{event_id}/chat` và helper `validate_plan_generate_request` cho `/plans/generate`.
- **Hợp đồng Redis Stream `ai:tasks` (khớp cho `backend/app/worker.py` — `TASK-401`)**:
  - `task_type`: `"GENERATE_PLAN"` hoặc `"AGENT_QA"`.
  - `payload` (JSON): `event_id`, `message_id`, `user_id`, `content`, `message_type`, `destination`, `start_date`, `end_date`, `duration_days`, `date_expression`, `budget_tier`, `dietary_preferences`, `metadata`.

---

## 💬 8. Cơ Chế Chủ Động Hỏi Lại Khi Cần & Đảm Bảo Ràng Buộc Cốt Lõi (Proactive Clarification & Strict Constraint Invariance)

Để trả lời câu hỏi: *"Khi mở rộng gợi ý thêm phương án mới (PA 4, 5, 6...), Agent có hỏi lại người dùng nếu cần không, và có bắt buộc phải tuân thủ đúng yêu cầu/ràng buộc ban đầu không?"*, TripMate AI chuẩn hóa cơ chế **Tương tác làm rõ có kiểm soát (Human-in-the-Loop Clarification Loop)**:

### 8.1. Khi nào Agent Chủ Động Hỏi Lại (Interactive Clarification Trigger)?
Agent không bao giờ "đoán mò trong bóng tối" khi các phương án liên tục bị từ chối:
1. **Thu thập lý do từ chối tự động**:
   - Mỗi khi thành viên vote DOWN một điểm dừng, hệ thống cho phép nhập lý do ngắn (trường `comment` trong bảng `core.plan_votes`, ví dụ: *"Quán này ồn ào quá"*, *"Không thích ăn hải sản"*).
   - Khi người dùng bấm nút **"Gợi ý thêm phương án mới" (Fetch More Alternatives)**, hệ thống tự động tổng hợp các comment này gửi cho AI Agent.
2. **Chủ động gửi câu hỏi gợi mở vào Group Chat**:
   - Nếu nhóm không để lại comment hoặc lý do từ chối chưa rõ ràng, Agent **tự động gửi một tin nhắn hội thoại vào kênh chat chung của phòng**:
     > 🤖 **TripMate AI**: *"Mình thấy nhóm mình chưa ưng ý cả 3 quán vừa rồi ở điểm dừng này. Các bạn có mong muốn cụ thể nào mới không (ví dụ: muốn đổi từ hải sản sang đồ nướng/lẩu, cần quán có phòng riêng yên tĩnh, hay muốn tầm giá bình dân hơn) để mình tìm chính xác nhất cho nhóm nhé?"*
   - Sau khi thành viên trả lời trong chat, Agent bóc tách ý định mới (Intent & Constraints Extraction) để đưa vào lượt truy vấn tiếp theo.

### 8.2. Nguyên Tắc Bất Biến: 100% Phương Án Mới Vẫn Phải Thỏa Mãn Ràng Buộc Cốt Lõi (Strict Constraint Invariance)
Dù tìm kiếm thêm phương án mới dựa trên câu trả lời làm rõ của nhóm, **Agent BẮT BUỘC PHẢI TUÂN THỦ TUYỆT ĐỐI 5 RÀNG BUỘC KỸ THUẬT**:

| Tiêu chuẩn ràng buộc | Quy tắc kiểm định bắt buộc của Agent | Hậu quả nếu vi phạm |
|---|---|---|
| **1. Bán kính Gom Cụm Địa Lý (Distance Guard)** | Điểm mới bắt buộc phải nằm trong bán kính **$\le 2.5$\,km** (Haversine) và thời gian di chuyển **$\le 20$\,phút** so với điểm dừng trước đó trong nửa ngày. | **LOẠI BỎ NGAY LẬP TỨC** (tránh lộ trình chạy ziczac xuyên thành phố). |
| **2. Trần Ngân Sách Phân Bổ (Budget Parity)** | Mức giá ước tính (`estimated_cost`, `price_level`) phải tương thích với ngân sách phân bổ cho bữa ăn/hoạt động đó trong `BudgetBreakdownDTO`. | **CẢNH BÁO / TỰ ĐỘNG BÙ TRỪ** nếu vượt trần $> 5\%$. |
| **3. Giờ Mở Cửa Thực Tế (Opening Hours Guard)** | Bắt buộc kiểm tra giờ đóng/mở cửa thực tế từ Google Places API (`open_now`, `weekday_hours`) phải bao trùm khung giờ dự kiến ghé thăm. | **LOẠI BỎ NGAY LẬP TỨC** nếu điểm đóng cửa vào giờ đó. |
| **4. An Toàn Dị Ứng & Khẩu Vị (Dietary Safety)** | Đối chiếu thực đơn quán mới với `dietary_preferences` của cả phòng (không gợi ý quán hải sản nếu có thành viên dị ứng nặng; phải có món chay nếu có người ăn chay). | **CHẶN VÀ CHỌN QUÁN KHÁC**. |
| **5. Ép Khuôn Structured Output (Strict Schema)** | 100% thuộc tính bắt buộc (Place ID thật, GPS, giá, phương thức di chuyển, món ăn gợi ý) phải tuân thủ nghiêm ngặt Pydantic schema `PlaceStopDTO` cho CSDL quan hệ SQL. | **Pydantic v2 ép LLM format lại ngay lập tức**. |

$\implies$ **Kết luận**: Nhóm hoàn toàn có thể đổi sang Phương án 2, Phương án 3, Phương án 4... không giới hạn, Agent sẽ chủ động hỏi lại khi cần để hiểu đúng mong muốn, nhưng **tuyệt đối không bao giờ phá vỡ khung lịch trình, bán kính di chuyển và ngân sách chung** của cả chuyến đi!



