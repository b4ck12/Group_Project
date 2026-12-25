# 🗄️ Database Schema & Supabase Data Architecture
## Dự án: TripMate AI — Intelligent Group Activity & Travel Planning Platform

> Tài liệu chuẩn hóa kiến trúc cơ sở dữ liệu cho dự án TripMate AI, triển khai trên nền tảng **Supabase Managed PostgreSQL 16** (Deploy) và **PostgreSQL 16 Docker** (Local), kết nối qua **Supavisor Connection Pooler (port 6543, Transaction Mode)**, phân tách 2 schema chính (`core`, `checkpoints`), áp dụng chính sách bảo mật **Row Level Security (RLS)**, và giải quyết triệt để các nhận xét phản biện từ Giảng viên Hướng dẫn (Mục 2.1–2.6).

---

## 🏛️ 1. Kiến Trúc CSDL & Phân Định Lưu Trữ (Mục 2.1: Supabase vs. PostgreSQL vs. NoSQL)

### 1.1. Bản chất Supabase vs. PostgreSQL (Local Development vs. Production Deployment)
- **Cơ sở dữ liệu cốt lõi là PostgreSQL 16**: Toàn bộ định nghĩa bảng, kiểu dữ liệu, khóa ngoại (FK), chỉ mục (Index) và stored procedures đều được viết bằng SQL chuẩn cho PostgreSQL 16.
- **Môi trường chạy cục bộ (Local Development)**:
  - Sử dụng trực tiếp container **PostgreSQL 16** (`postgres:16-alpine` trong `docker-compose.yml`) hoặc Supabase CLI local.
  - Chuỗi kết nối trực tiếp tiêu chuẩn: `postgresql+asyncpg://postgres:postgres@localhost:5432/tripmate`.
- **Môi trường triển khai (Production Deployment)**:
  - Sử dụng **Supabase Managed PostgreSQL 16** trên nền tảng điện toán đám mây.
  - Kết nối qua **Supavisor Connection Pooler (port 6543, Transaction Mode)** để multiplex hàng trăm kết nối đồng thời từ các serverless/stateless instance:
    ```env
    DATABASE_URL=postgresql+asyncpg://postgres.project_ref:[PASSWORD]@aws-0-ap-southeast-1.pooler.supabase.com:6543/postgres?sslmode=require
    ```
  - Tận dụng hạ tầng bảo mật của Supabase: **Supabase Auth** và **Row Level Security (RLS)** phân quyền đa người dùng.
- **Kết luận**: Giữa Local và Deploy hoàn toàn không có sự xung đột hay khác biệt về cú pháp CSDL. Bản chất Supabase Cloud chính là PostgreSQL 16 được tích hợp thêm tầng công cụ quản lý và pooling.

### 1.2. Ép Thuộc Tính: Tại sao dùng SQL truyền thống thì bắt buộc phải Ép (Force) Đầu Ra của AI?
Giảng viên chỉ rõ: *Nếu dùng NoSQL (như MongoDB/DynamoDB) thì AI trả về cấu trúc tự do, thiếu trường nào cũng chấp nhận được; nhưng nếu đã chọn CSDL quan hệ SQL truyền thống thì bắt buộc phải ép (force) đầu ra của AI về chung một định dạng cố định với các thuộc tính bắt buộc.*

TripMate AI hiện thực hóa nguyên tắc này triệt để:
1. **Ép khuôn đầu ra bằng Pydantic Strict Schema (`PlanStopCreate`, `PlaceStopDTO`)**:
   - Sử dụng cơ chế Structured Outputs / Tool Calling của LLM với tham số kiểm định kiểu nghiêm ngặt (`strict=True`).
   - Mọi kết quả gợi ý từ AI bắt buộc phải trả về đủ 100% các trường cốt lõi: **ngày tháng (`stop_date`), thời gian cụ thể (`start_time`, `end_time`), tên địa điểm (`place_name`), mã định danh Place ID (`place_ref_id`), tọa độ GPS (`lat`, `lng`), mức giá ước tính (`estimated_cost`), phương thức di chuyển (`transport_mode`), chi phí di chuyển (`transit_cost`) và danh sách món ăn gợi ý (`recommended_dishes`)**.
   - Nếu LLM sinh thiếu bất kỳ thuộc tính bắt buộc nào, tầng Pydantic Validator ở Gateway sẽ tự động từ chối và ép mô hình sinh lại ngay lập tức trước khi chạm vào CSDL.
2. **Linh hoạt có kiểm soát bằng cột `JSONB` trong PostgreSQL**:
   - Các thông tin mở rộng mang tính biến thiên (danh sách 2 địa điểm dự phòng `backup_options`, metadata bổ sung từ Google Places, thực đơn món ăn chi tiết) được lưu trong cột `JSONB`.
   - Cách tiếp cận này giúp hệ thống vừa bảo đảm tính toàn vẹn tham chiếu (Foreign Keys, ACID, ràng buộc khóa) của SQL truyền thống, vừa có độ mềm dẻo của NoSQL mà **không cần duy trì thêm một CSDL thứ hai**.

### 1.3. Phân bổ lưu trữ dữ liệu rõ ràng trong hệ thống
| Tầng lưu trữ | Công nghệ | Dữ liệu quản lý | Vòng đời dữ liệu |
| :--- | :--- | :--- | :--- |
| **Relational Data (`core` schema)** | **Supabase PostgreSQL 16** (Deploy) / **PostgreSQL 16 Docker** (Local) | `users`, `events`, `event_members`, `invitations`, `plans`, `plan_stops`, `plan_votes`, `chat_messages` | Bền vững (Persistent, ACID transactions) |
| **State Persistence (`checkpoints`)** | **Supabase PostgreSQL 16** | `checkpoints.agent_checkpoints` (SQLAlchemy 2.0 Async JSONB snapshot qua DAL) | Bền vững theo phiên phòng (`event_id`) |
| **Ephemeral L2 Cache** | **Upstash Redis 7** | Cache kết quả tìm kiếm Google Places API (`places_search:`, `place_details:`) | Tạm thời (TTL 24 giờ, tự xóa) |

---

## ⚡ 2. Cấu Hình Supavisor Connection Pooler (Port 6543)

- **Vấn đề**: Khi $50$--$100$ người dùng đồng thời (CCU) trong $10$--$20$ phòng cùng chat và vote, số lượng kết nối client có thể tăng vọt lên hơn 200 connection, dễ làm cạn kiệt connection pool của PostgreSQL.
- **Giải pháp**: Hệ thống kết nối qua **Supavisor Pooler tại port 6543 ở chế độ Transaction Mode**:
  - Multiplex **200+ phiên client đồng thời** chỉ thông qua **15 kết nối vật lý** tới PostgreSQL.
  - Sử dụng biến môi trường:
    ```env
    # Kết nối qua Supavisor Pooler (Dùng cho FastAPI Web Service & AI Agent Worker (OpenAI SDK))
    DATABASE_URL=postgresql+asyncpg://postgres.project_ref:[PASSWORD]@aws-0-ap-southeast-1.pooler.supabase.com:6543/postgres?sslmode=require
    # Kết nối trực tiếp Direct Connection (Chỉ dùng cho Alembic migration DDL)
    DIRECT_URL=postgresql+asyncpg://postgres:[PASSWORD]@db.project_ref.supabase.co:5432/postgres?sslmode=require
    ```
  - **Tối ưu `asyncpg` trong `backend/app/core/database.py`**: Hàm `build_async_engine_connect_args()` tự động nhận diện Supavisor Transaction Mode (`:6543` hoặc `pooler.supabase.com`) và tắt cache prepared statements (`statement_cache_size=0`, `prepared_statement_cache_size=0`).

### 2.1. Bảng `checkpoints.agent_checkpoints` & `AgentCheckpointDAL` (`TASK-309`)
Trạng thái `AgentState` được lưu trữ bền bỉ dưới dạng JSONB snapshot theo phiên phòng (`event_id`) để khôi phục tự động khi AI Worker restart mà không dùng LangGraph:

```sql
CREATE SCHEMA IF NOT EXISTS checkpoints;

CREATE TABLE checkpoints.agent_checkpoints (
    id                  VARCHAR PRIMARY KEY,
    created_at          TIMESTAMPTZ NOT NULL,
    updated_at          TIMESTAMPTZ NOT NULL,
    event_id            VARCHAR(255) NOT NULL,
    version             INTEGER NOT NULL,
    phase               VARCHAR(50) NOT NULL,
    step_count          INTEGER NOT NULL DEFAULT 0,
    macro_locked        BOOLEAN NOT NULL DEFAULT FALSE,
    final_locked        BOOLEAN NOT NULL DEFAULT FALSE,
    is_latest           BOOLEAN NOT NULL DEFAULT TRUE,
    state_payload       JSONB NOT NULL,
    checkpoint_metadata JSONB,
    CONSTRAINT uq_agent_checkpoints_event_version UNIQUE (event_id, version)
);

CREATE INDEX ix_checkpoints_agent_checkpoints_event_id
    ON checkpoints.agent_checkpoints (event_id);
CREATE INDEX ix_checkpoints_agent_checkpoints_event_latest
    ON checkpoints.agent_checkpoints (event_id, is_latest);
```

- **SQLAlchemy Model**: `backend/app/models/checkpoint.py` (`AgentCheckpoint`, migration `c3d4e5f6a7b9_add_agent_checkpoints_table.py`).
- **Async DAL**: `backend/app/ai_agents/dal.py` (`AgentCheckpointDAL`, `CheckpointRecord`, `CheckpointNotFoundError`, `CheckpointPersistenceError`) hỗ trợ:
  - `save_checkpoint(state, metadata=None, session=None)`: tăng `version`, lật `is_latest=False` cho bản cũ, ghi snapshot JSONB mới trong transaction ngắn (tương thích Supavisor port 6543).
  - `load_latest_checkpoint(event_id)` / `load_latest_state(event_id)` / `load_checkpoint_by_version(event_id, version)` / `list_checkpoints(event_id, limit=20)`.
  - `recover_or_initialize_state(event_id, default_factory=...)`: khôi phục trạng thái sau khi container restart.
  - `sync_consensus_locks(event_id, macro_locked=..., final_locked=...)`: đồng bộ khóa đồng thuận của Host (`MACRO_PLANNING` -> `MICRO_CURATION` -> `FINALIZED`) và kiểm tra ràng buộc bất biến.
  - `delete_checkpoints(event_id)`: xóa toàn bộ checkpoint của phòng.

---

## 📊 3. Sơ Đồ Quan Hệ Thực Thể (ERD - `core` Schema Mới)

> **Cải tiến sau phản biện của Giảng viên**:
> 1. **Xóa bỏ hoàn toàn bảng `expenses`**: Hệ thống không tích hợp cổng thanh toán trực tuyến, việc giữ lại bảng chi phí chỉ để hiển thị là dư thừa và làm rối CSDL (Mục 2.3).
> 2. **Làm rõ quan hệ `Event` và `Plan` là `1-to-N`**: Giảng viên chất vấn quan hệ 1-1 làm bảng Event bị thừa. Nhóm khẳng định quan hệ là **1 Event (Workspace phòng) chứa N Plans (Các phiên bản lộ trình theo giai đoạn)**, do đó bảng Event hoàn toàn cần thiết để quản lý phòng cộng tác (Mục 2.2).
> 3. **Bổ sung liên kết lưu vết không ghi đè**: Cột `replaced_by_stop_id` trên `plan_stops` và `parent_plan_id` trên `plans` giúp truy vết lịch sử trọn vẹn qua 4 giai đoạn mà không xóa mất dữ liệu cũ (Mục 2.5).
> 4. **Bổ sung thuộc tính món ăn trong quán**: Cột `recommended_dishes` trên `plan_stops` phục vụ gợi ý món ăn đặc trưng vùng miền và món ăn cụ thể tại quán theo ý kiến thành viên nhóm (Mục 2.4).

```mermaid
erDiagram
    User ||--o{ EventMember : joins
    User ||--o{ Plan : creates
    User ||--o{ PlanVote : votes
    User ||--o{ ChatMessage : sends
    User ||--o{ Invitation : sent_or_received
    User ||--o{ Friendship : connects
    User ||--o{ TripMemory : posts

    Event ||--o{ EventMember : contains
    Event ||--o{ EventJoinRequest : receives
    Event ||--o{ Plan : "workspace holds 1-to-N versioned"
    Event ||--o{ ChatMessage : "holds group channel"
    Event ||--o{ Invitation : invites
    Event ||--o{ TripMemory : records
    Event ||--o{ ChecklistItem : tracks

    Plan ||--o{ PlanStop : includes
    Plan ||--o{ Plan : "parent_version"
    PlanStop ||--o{ PlanVote : receives
    PlanStop ||--o{ PlanStop : "replaced_by (non-destructive history)"
    TripMemory ||--o{ MemoryComment : has
```

---

## 📜 4. Chi Tiết Các Bảng Dữ Liệu Cốt Lõi (`core` Schema)

### 4.1. Bảng `users` & `event_members` (Người dùng & Phân quyền)
```sql
-- users: Thông tin người dùng đồng bộ với Supabase Auth
CREATE TABLE core.users (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    email VARCHAR(255) UNIQUE NOT NULL,
    password_hash VARCHAR(255),
    full_name VARCHAR(255) NOT NULL,
    avatar_url TEXT,
    cover_url TEXT,
    bio TEXT,
    quote VARCHAR(300),
    interests JSONB,           -- Sở thích cá nhân tùy chỉnh
    photos JSONB,              -- Bộ sưu tập ảnh cá nhân
    dietary_preferences JSONB, -- Sở thích ăn uống: chay, dị ứng, kiêng cay...
    app_settings JSONB,        -- Cài đặt cá nhân: show_all_plan_details (default false), show_agent_trace, weather_rain_alert...
    is_email_verified BOOLEAN NOT NULL DEFAULT TRUE, -- Cờ xác minh email qua OTP 6 chữ số (register LOCAL đặt FALSE cho đến khi verify)
    role VARCHAR(50) DEFAULT 'USER', -- USER, ADMIN
    provider VARCHAR(50) DEFAULT 'LOCAL', -- LOCAL, GOOGLE, FACEBOOK
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

-- user_posts: Bài viết cá nhân trên tường hồ sơ người dùng (migration f6a7b8c9d0e1)
CREATE TABLE core.user_posts (
    id VARCHAR PRIMARY KEY,
    user_id VARCHAR NOT NULL REFERENCES core.users(id) ON DELETE CASCADE,
    content TEXT NOT NULL,
    image_url TEXT,
    location VARCHAR(200),
    likes_json JSONB DEFAULT '[]'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX ix_core_user_posts_user_id ON core.user_posts (user_id);

-- event_members: Quản lý thành viên phòng và phân quyền Host vs Member
CREATE TABLE core.event_members (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    event_id UUID NOT NULL REFERENCES core.events(id) ON DELETE CASCADE,
    user_id UUID NOT NULL REFERENCES core.users(id) ON DELETE CASCADE,
    role VARCHAR(50) NOT NULL DEFAULT 'MEMBER', -- HOST, MEMBER, VIEWER
    dietary_notes TEXT, -- Ghi chú ăn uống cụ thể cho chuyến đi này
    joined_at TIMESTAMPTZ DEFAULT NOW(),
    CONSTRAINT uq_event_member UNIQUE (event_id, user_id)
);

-- invitations: Quản lý link mời tham gia phòng (token) & lời mời đích danh (TASK-203)
CREATE TABLE core.invitations (
    id VARCHAR PRIMARY KEY,
    event_id VARCHAR NOT NULL REFERENCES core.events(id) ON DELETE CASCADE,
    invited_by VARCHAR NOT NULL REFERENCES core.users(id) ON DELETE CASCADE,
    email VARCHAR,
    invited_user_id VARCHAR REFERENCES core.users(id) ON DELETE SET NULL,
    token VARCHAR(128) UNIQUE,
    role core.eventrole NOT NULL DEFAULT 'MEMBER', -- MEMBER | VIEWER khi mời; HOST dùng API phân quyền sau
    status core.invitationstatus NOT NULL DEFAULT 'PENDING',
    expires_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT chk_invite_target_exists CHECK (
        email IS NOT NULL OR invited_user_id IS NOT NULL OR token IS NOT NULL
    )
);
CREATE INDEX ix_core_invitations_token ON core.invitations (token);
CREATE INDEX ix_invitations_event_id ON core.invitations (event_id);
```

### 4.2. Bảng `events` & `plans` (Mục 2.2: Tối ưu Quan hệ 1-to-N & Giải Trình Bảng Event Không Thừa)
- **Chất vấn của GVHD**: *"Tại sao tách rời bảng Event và Plan nếu quan hệ là 1-1? Bảng Event đang bị thừa."*
- **Giải trình & Thiết kế chuẩn hóa**:
  - Quan hệ giữa `Event` và `Plan` **KHÔNG PHẢI LÀ 1-1, MÀ LÀ 1-TO-N (Một Event chứa Nhiều Plan)**.
  - **`events` (Không gian phòng cộng tác / Workspace)**:
    - Tồn tại độc lập ngay từ thời điểm Host tạo phòng để gửi link mời bạn bè (`invitations`), chat thảo luận sở thích (`chat_messages`), cấu hình ngân sách dự kiến và khung thời gian tổng quát.
    - Một Event có thể chưa có Plan nào (giai đoạn mới lập phòng bàn bạc), hoặc có nhiều phiên bản Plan được sinh ra qua các lần tinh chỉnh.
  - **`plans` (Các phiên bản lịch trình cụ thể / Plan Snapshots)**:
    - Đại diện cho từng phiên bản kế hoạch cụ thể của phòng (`version_number = 1, 2, 3...`) ứng với các giai đoạn: vừa tạo (`INITIAL`), đang bình chọn (`VOTING`), đã chốt (`FINALIZED`), và đang thực hiện có chỉnh sửa (`ONGOING`).
    - Có liên kết `parent_plan_id` trỏ về phiên bản kế hoạch trước đó để so sánh lịch sử biến động.

```sql
-- events: Phòng cộng tác lập kế hoạch chuyến đi (Workspace)
CREATE TABLE core.events (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name VARCHAR(255) NOT NULL,
    scope VARCHAR(50) NOT NULL DEFAULT 'VACATION', -- DAY_HANGOUT, VACATION
    start_date TIMESTAMPTZ NOT NULL,
    end_date TIMESTAMPTZ NOT NULL,
    destination VARCHAR(255) NOT NULL, -- Điểm đến bắt buộc (Location constraint)
    location VARCHAR(255),
    budget_tier VARCHAR(50), -- BUDGET, MODERATE, LUXURY
    total_budget DECIMAL(12, 2), -- Ngân sách ước tính tổng của cả nhóm
    macro_locked BOOLEAN DEFAULT FALSE, -- Chốt Consensus 1 (Lộ trình vĩ mô)
    final_locked BOOLEAN DEFAULT FALSE, -- Chốt Consensus 2 (Điểm dừng chi tiết)
    created_by UUID REFERENCES core.users(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

-- plans: Các phiên bản lịch trình theo giai đoạn (1 Event - N Plans)
CREATE TABLE core.plans (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    event_id UUID NOT NULL REFERENCES core.events(id) ON DELETE CASCADE,
    version_number INT NOT NULL DEFAULT 1,
    parent_plan_id UUID REFERENCES core.plans(id) ON DELETE SET NULL,
    title VARCHAR(255) NOT NULL,
    status VARCHAR(50) DEFAULT 'INITIAL', -- INITIAL, VOTING, FINALIZED, ONGOING, COMPLETED, ARCHIVED
    is_ai_generated BOOLEAN DEFAULT FALSE,
    is_active BOOLEAN DEFAULT TRUE,
    total_budget DECIMAL(12, 2) DEFAULT 0, -- Tổng chi phí ước tính của phiên bản Plan này (phân biệt với events.total_budget là trần ngân sách phòng)
    created_by_id UUID REFERENCES core.users(id) ON DELETE SET NULL,
    macro_roadmap JSONB,
    change_summary VARCHAR(500),
    locked_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    CONSTRAINT uq_event_plan_version UNIQUE (event_id, version_number)
);
```

### 4.3. Bảng `plan_stops` & `plan_votes` (Mục 2.4 & 2.5: Đầy Đủ Thuộc Tính, Món Ăn Trong Quán & Lưu Vết Không Ghi Đè)
Một `Plan` được cấu thành từ một chuỗi tuần tự gồm nhiều điểm dừng (`plan_stops`). Theo yêu cầu của GVHD:
1. **Ép buộc đầy đủ thuộc tính chi tiết (Mục 2.4)**:
   - Ngày tháng cụ thể: `stop_date`, `day_number`.
   - Địa điểm cụ thể: `place_name`, `place_ref_id` (Google Place ID thật 100%), `address`, tọa độ GPS `lat`, `lng`, phân loại `category`.
   - Thời gian cụ thể: `start_time`, `end_time`, `duration_minutes`, `time_slot`.
   - Giá tiền cụ thể: `estimated_cost` (giá tham quan/ăn uống dự toán) và `transit_cost` (tiền di chuyển giữa 2 điểm).
   - Phương thức di chuyển: `transport_mode` (`WALKING`, `MOTORBIKE`, `TAXI_GRAB`, `CAR`, `BUS`, `TRAIN`, `FLIGHT`, `BOAT`).
   - **Gợi ý món ăn tại quán (`recommended_dishes`)**: Lưu danh sách các món ăn signature/đặc sản của quán kèm nhãn phù hợp với khẩu vị từng thành viên nhóm (ăn chay, không cay, không hải sản...).
2. **Quản lý trạng thái và lưu vết không ghi đè (Mục 2.5)**:
   - `stop_status`: Trạng thái chi tiết của điểm dừng (`INITIAL_PROPOSED`, `VOTING_OPEN`, `SELECTED_AFTER_VOTE`, `REJECTED_IN_VOTE`, `FINALIZED_LOCKED`, `ONGOING_ACTIVE`, `ADAPTED_ON_TRIP`, `SKIPPED_ON_TRIP`, `COMPLETED`).
   - `is_initial_stop`: `TRUE` nếu là điểm thuộc danh sách ban đầu do AI gợi ý.
   - `is_finalized_stop`: `TRUE` nếu là điểm thuộc danh sách chính thức đã được Host khóa sau khi vote.
   - `replaced_by_stop_id`: Khóa ngoại tự tham chiếu tới điểm dừng mới thay thế, giúp truy vết toàn vẹn lịch sử thay đổi (ví dụ: điểm bị vote DOWN hoặc đổi lúc trời mưa) mà không làm mất dữ liệu cũ.
   - `change_reason`: Lý do thay đổi (ví dụ: *"Trời mưa lớn tại Bà Nà Hills, đổi sang quán cafe trong nhà"* hoặc *"Nhóm bình chọn đổi quán bún bò"*).

```sql
-- plan_stops: Chi tiết các điểm dừng có đầy đủ thuộc tính và lưu vết lịch sử 4 giai đoạn
CREATE TABLE core.plan_stops (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    plan_id UUID NOT NULL REFERENCES core.plans(id) ON DELETE CASCADE,
    day_number INT NOT NULL DEFAULT 1,
    stop_date DATE NOT NULL,
    time_slot VARCHAR(50), -- MORNING, AFTERNOON, EVENING
    order_index INT NOT NULL,
    place_name VARCHAR(255) NOT NULL,
    place_ref_id VARCHAR(255) NOT NULL, -- Google Place ID thật
    address VARCHAR(500),
    lat DOUBLE PRECISION NOT NULL,
    lng DOUBLE PRECISION NOT NULL,
    category VARCHAR(50) NOT NULL, -- RESTAURANT, CAFE, ATTRACTION, HOTEL, ENTERTAINMENT
    start_time TIMESTAMPTZ NOT NULL,
    end_time TIMESTAMPTZ NOT NULL,
    duration_minutes INT DEFAULT 90,
    estimated_cost DECIMAL(10, 2) DEFAULT 0,

    -- Thuộc tính di chuyển (Mục 2.4)
    transport_mode VARCHAR(50) DEFAULT 'TAXI_GRAB', -- WALKING, MOTORBIKE, TAXI_GRAB, CAR, BUS, TRAIN, FLIGHT, BOAT
    transit_duration_minutes INT,
    transit_distance_km DOUBLE PRECISION,
    transit_cost DECIMAL(10, 2) DEFAULT 0,

    -- Gợi ý món ăn trong quán theo sở thích thành viên (Mục 2.4)
    recommended_dishes JSONB, -- Ví dụ: [{"dish_name": "Bánh xèo tôm nhảy", "estimated_price": 50000, "tags": ["Đặc sản", "Không cay"]}, {"dish_name": "Bánh tráng cuốn thịt heo", "estimated_price": 70000, "tags": ["Phổ biến"]}]

    -- Quản lý trạng thái và lưu vết lịch sử 4 giai đoạn không ghi đè (Mục 2.5)
    stop_status VARCHAR(50) NOT NULL DEFAULT 'INITIAL_PROPOSED',
    is_initial_stop BOOLEAN NOT NULL DEFAULT TRUE,
    is_finalized_stop BOOLEAN NOT NULL DEFAULT FALSE,
    replaced_by_stop_id UUID REFERENCES core.plan_stops(id) ON DELETE SET NULL,
    change_reason VARCHAR(500),
    locked_at TIMESTAMPTZ,

    candidate_options JSONB, -- Danh sách các ứng viên có mức độ phù hợp đạt chuẩn hiển thị đồng thời trong thẻ trạm để cả nhóm vote trực tiếp
    selected_candidate_id VARCHAR(100), -- ID ứng viên đang dẫn đầu hoặc đã được chọn
    backup_options JSONB, -- Danh sách các phương án thay thế dự phòng khẩn cấp khi gặp sự cố
    note TEXT,
    metadata JSONB,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

-- plan_votes: Phiếu vote của từng thành viên cho ứng viên cụ thể trong trạm dừng
CREATE TABLE core.plan_votes (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    stop_id UUID NOT NULL REFERENCES core.plan_stops(id) ON DELETE CASCADE,
    user_id UUID NOT NULL REFERENCES core.users(id) ON DELETE CASCADE,
    candidate_id VARCHAR(100) NOT NULL, -- ID của ứng viên được thành viên lựa chọn trong danh sách candidate_options
    candidate_name VARCHAR(255), -- Tên ứng viên được chọn
    comment TEXT,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    CONSTRAINT uq_stop_user_vote UNIQUE (stop_id, user_id)
);
```

### 4.4. Bảng `chat_messages` (Kênh Thảo Luận Chung Của Cả Nhóm & Định Hướng Phản Hồi)
Bảng `chat_messages` liên kết trực tiếp với `event_id`, khẳng định đây là **kênh chat chung duy nhất của cả phòng (Group Channel)**:
- Tất cả thành viên trong phòng cùng gửi và nhận tin nhắn trên một dòng thời gian hội thoại duy nhất.
- Cột `message_type` phân biệt rõ ràng:
  - `'CHAT'`: Tin nhắn trao đổi, tán gẫu thông thường giữa các thành viên (hỗ trợ Emoji).
  - `'PREP_FORM'`: Tin nhắn gửi từ **Phụ lục · Chuẩn bị chuyến đi** ngay trong Chat (Điểm đến, Thời lượng, Lịch rảnh, Ngân sách, Sở thích).
  - `'AGENT_QA'`: Tin nhắn hỏi đáp giải đáp thắc mắc du lịch, kinh nghiệm, gợi ý món ăn đặc sản vùng miền.
  - `'AGENT_TRIGGER'`: Lệnh gọi Agent bắt đầu quy trình lập / điều chỉnh lịch trình (đã qua kiểm tra bộ lọc).
  - `'SYSTEM'`: Thông báo hệ thống (ví dụ: thành viên mới tham gia, lộ trình đã được chốt).

```sql
CREATE TABLE core.chat_messages (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    event_id UUID NOT NULL REFERENCES core.events(id) ON DELETE CASCADE,
    user_id UUID REFERENCES core.users(id) ON DELETE SET NULL,
    role VARCHAR(50) NOT NULL DEFAULT 'USER', -- USER, AI, SYSTEM
    message_type VARCHAR(50) NOT NULL DEFAULT 'CHAT', -- CHAT, PREP_FORM, AGENT_QA, AGENT_TRIGGER, SYSTEM
    content TEXT NOT NULL,
    metadata JSONB, -- Lưu trữ agent_trace, filterValidation hoặc payload gợi ý
    created_at TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX idx_chat_event_time ON core.chat_messages(event_id, created_at);
```

### 4.5. Bảng Mở Rộng Đồng Bộ `fe_demo` (`friendships`, `event_join_requests`, `trip_memories`, `checklist_items`)
Để toàn bộ hệ thống vận hành đầy đủ như `design/fe_demo` (không có gói VIP/thanh toán trực tuyến), bổ sung các bảng sau trong `core` schema:

```sql
-- Yêu cầu xin tham gia phòng (APPROVAL_REQUIRED / FRIENDS_AUTO cho người lạ & thành viên mời)
CREATE TABLE core.event_join_requests (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    event_id UUID NOT NULL REFERENCES core.events(id) ON DELETE CASCADE,
    user_id UUID NOT NULL REFERENCES core.users(id) ON DELETE CASCADE,
    message TEXT,
    status VARCHAR(30) NOT NULL DEFAULT 'PENDING', -- PENDING, APPROVED, REJECTED
    created_at TIMESTAMPTZ DEFAULT NOW()
);

-- Mạng lưới bạn bè & lời mời kết bạn
CREATE TABLE core.friendships (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    requester_id UUID NOT NULL REFERENCES core.users(id) ON DELETE CASCADE,
    addressee_id UUID NOT NULL REFERENCES core.users(id) ON DELETE CASCADE,
    status VARCHAR(30) NOT NULL DEFAULT 'PENDING', -- PENDING, ACCEPTED
    created_at TIMESTAMPTZ DEFAULT NOW(),
    CONSTRAINT uq_friendship UNIQUE (requester_id, addressee_id)
);

-- Bài viết cá nhân trên tường hồ sơ người dùng (ProfileSettingsView & UserProfileModal)
CREATE TABLE core.user_posts (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES core.users(id) ON DELETE CASCADE,
    content TEXT NOT NULL,
    image_url TEXT,
    location VARCHAR(200),
    likes_json JSONB DEFAULT '[]',
    created_at TIMESTAMPTZ DEFAULT NOW()
);

-- Nhật ký chuyến đi (MemoriesView) & Bình luận
CREATE TABLE core.trip_memories (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    event_id UUID NOT NULL REFERENCES core.events(id) ON DELETE CASCADE,
    author_id UUID NOT NULL REFERENCES core.users(id) ON DELETE CASCADE,
    title VARCHAR(255),
    stop_name VARCHAR(255),
    location_area VARCHAR(255),
    rating INT CHECK (rating BETWEEN 1 AND 5),
    caption TEXT NOT NULL,
    image_url TEXT,
    likes UUID[] DEFAULT '{}',
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE core.memory_comments (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    memory_id UUID NOT NULL REFERENCES core.trip_memories(id) ON DELETE CASCADE,
    author_id UUID NOT NULL REFERENCES core.users(id) ON DELETE CASCADE,
    content TEXT NOT NULL,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

-- Checklist hành lý theo chuyến đi (ChecklistView)
CREATE TABLE core.checklist_items (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    event_id UUID NOT NULL REFERENCES core.events(id) ON DELETE CASCADE,
    label VARCHAR(255) NOT NULL,
    category VARCHAR(100),
    is_checked BOOLEAN NOT NULL DEFAULT FALSE,
    assigned_to UUID REFERENCES core.users(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ DEFAULT NOW()
);
```

---

## 🛡️ 5. Kịch Bản Vận Hành Lịch Sử 4 Giai Đoạn (Mục 2.5: Non-destructive Plan Versioning & Stop Tracking)

Hệ thống **tuyệt đối không ghi đè dữ liệu** khi nhóm bình chọn, chốt lịch hoặc khi xảy ra thay đổi đột xuất trong chuyến đi. Cơ chế hoạt động theo **2 tầng song song** với **quy tắc Clone Plan tự động (Deep-Copy bản ghi `Plan` + `INSERT` mới các `PlanStop` hợp lệ — tuyệt đối không `UPDATE plan_id` của stop cũ)**:

1. **`v1 (INITIAL / VOTING)`**: AI tạo phiên bản đầu tiên (`version_number = 1, parent_plan_id = NULL`). Trong lúc bình chọn, mọi thay đổi ứng viên đều giữ vết ngay trên `v1` thông qua `candidate_options`, `selected_candidate_id` và `replaced_by_stop_id`.
2. **`v1` $\xrightarrow{\text{final-lock}}$ Clone `v2 (FINALIZED, parent_plan_id = v1)`**: Đóng băng `v1` (`is_active = FALSE`), tạo bản `Plan v2` (`is_active = TRUE, locked_at = NOW()`), và `INSERT` mới các `PlanStop` đã được chọn sang `v2` (`is_finalized_stop = TRUE`).
3. **`v2` $\xrightarrow{\text{adapt trời mưa}}$ Clone `v3 (ONGOING, parent_plan_id = v2)`**: Khi đang đi thực tế gặp biến cố lần đầu trên `v2` (`FINALIZED`), giữ nguyên `v2` bất biến (`is_active = FALSE`), tự động clone sang `Plan v3` (`ONGOING`), đánh dấu stop cũ trên `v3` là `SKIPPED_ON_TRIP` kèm `change_reason` và chèn stop trong nhà mới (`ADAPTED_ON_TRIP`, liên kết `replaced_by_stop_id`).

| Giai đoạn | Phiên bản & Trạng thái `Plan` | Trạng thái `PlanStop` | Cơ chế lưu dữ liệu không mất dấu |
| :--- | :---: | :---: | :--- |
| **1. Khởi tạo (Initial Plan)** | `v1`: `INITIAL` | `INITIAL_PROPOSED` | AI tạo bản kế hoạch đầu tiên (`v1`). Mọi điểm dừng ban đầu được gắn `is_initial_stop = TRUE`. |
| **2. Bình chọn (Voting)** | `v1`: `VOTING` | `VOTING_OPEN` | Mở thẻ trạm hiển thị đồng thời `candidate_options`. Thành viên bỏ phiếu chọn `candidate_id` trong `plan_votes`. Khi đạt Quorum ($\ge 60\%-70\%$), ứng viên được xác nhận (`stop_status = 'SELECTED_AFTER_VOTE'`, `selected_candidate_id`) và tự động mở khóa tuần tự trạm kế tiếp. |
| **3. Chốt lịch trình (Finalized)** | `v2`: `FINALIZED` (`parent=v1`) | `FINALIZED_LOCKED` | Host bấm `final-lock`: đóng băng `v1`, **clone sang `Plan v2`**, khóa (`locked_at = NOW()`) và gắn `is_finalized_stop = TRUE` cho các stop của `v2`. |
| **4. Thực hiện thực tế (Ongoing)** | `v3`: `ONGOING` (`parent=v2`) | `ONGOING_ACTIVE` / `ADAPTED_ON_TRIP` / `SKIPPED_ON_TRIP` | Khi trời mưa, **clone `v2` $\rightarrow$ `v3`** (nếu chưa ở `ONGOING`); trên `v3`, điểm ngoài trời cũ chuyển `SKIPPED_ON_TRIP` (lý do: *"Trời mưa lớn"*), điểm trong nhà mới chèn với `ADAPTED_ON_TRIP`, trỏ `replaced_by_stop_id`. |

### Ví Dụ Truy Vấn Chuỗi Phiên Bản & 3 Mốc Lịch Sử Bất Biến:
1. **Lấy toàn bộ chuỗi phiên bản `Plan` của phòng (chứng minh `1 Event — N Plans`)**:
   ```sql
   SELECT id, version_number, parent_plan_id, status, is_active, total_budget, change_summary, locked_at
   FROM core.plans
   WHERE event_id = :event_id
   ORDER BY version_number ASC;
   ```
2. **Lấy chi tiết điểm dừng bất biến của bất kỳ mốc nào (`v1 Initial` / `v2 Finalized` / `v3 Ongoing`)**:
   ```sql
   -- Không bao giờ bị ảnh hưởng khi v3 sửa giờ, thứ tự, phương tiện hay ngân sách!
   SELECT * FROM core.plan_stops
   WHERE plan_id = :target_plan_version_id
   ORDER BY day_number, order_index;
   ```
3. **Dùng `is_initial_stop` & `is_finalized_stop` làm Origin Badge ngay trên phiên bản đang xem**:
   ```sql
   SELECT id, place_name, stop_status, is_initial_stop, is_finalized_stop, replaced_by_stop_id, change_reason
   FROM core.plan_stops
   WHERE plan_id = :target_plan_version_id
     AND stop_status IN ('FINALIZED_LOCKED', 'ONGOING_ACTIVE', 'ADAPTED_ON_TRIP', 'SKIPPED_ON_TRIP')
   ORDER BY day_number, order_index;
   ```
$\implies$ Nhờ thiết kế 2 tầng này, nhóm có thể đối chiếu trọn vẹn cả **ngân sách/trạng thái cấp Plan (`v1 → v2 → v3`)** lẫn **nguồn gốc từng điểm dừng (`is_initial_stop` / `is_finalized_stop` / `replaced_by_stop_id`)** mà 0% dữ liệu bị ghi đè mất dấu!

### Triển Khai Dịch Vụ Truy Vấn (`TASK-415` — `PlanHistoryService`)
- **`backend/app/services/plan_history_service.py`** cung cấp 3 phương thức chỉ-đọc (an toàn IDOR theo `event_id` và nạp sẵn `stops` qua `selectinload`):
  1. `list_event_plans(db, event_id)` $\rightarrow$ `GET /api/v1/events/{event_id}/plans`: Trả về toàn bộ danh sách `PlanResponse` sắp xếp theo `version_number ASC`, trong đó `stops` mỗi bản được sắp theo `(day_number, order_index)`.
  2. `get_plan_detail(db, event_id, plan_id)` $\rightarrow$ `GET /api/v1/events/{event_id}/plans/{plan_id}`: Trả về chi tiết một phiên bản `PlanResponse` kèm `stops` đã sắp thứ tự.
  3. `get_plan_stage_history(db, event_id, plan_id)` $\rightarrow$ `GET /api/v1/events/{event_id}/plans/{plan_id}/history`: Trả về `PlanStageHistoryResponse` gồm `version_chain` (`List[PlanVersionSummary]` của toàn bộ `plans` thuộc Event) và 4 nhóm điểm dừng được gom dọc theo chuỗi kế thừa `parent_plan_id` từ gốc tới `plan_id`:
     - `initial_stops`: `is_initial_stop = TRUE` (bảo toàn mốc AI gợi ý ở `v1` kể cả khi đang xem lịch sử của `v3`).
     - `finalized_stops`: `is_finalized_stop = TRUE` hoặc `stop_status = 'FINALIZED_LOCKED'` (bảo toàn mốc đã chốt ở `v2`).
     - `ongoing_stops`: `stop_status IN ('ONGOING_ACTIVE', 'ADAPTED_ON_TRIP', 'COMPLETED')`.
     - `rejected_or_skipped_stops`: `stop_status IN ('REJECTED_IN_VOTE', 'SKIPPED_ON_TRIP')`, giữ nguyên `replaced_by_stop_id` và `change_reason`.

---

## 🔍 6. Bộ Lọc Đầu Vào Cốt Lõi (Input Filter Layer)

Để tránh lãng phí chi phí token LLM và hạn chế rủi ro ảo giác, hệ thống bổ sung **Bộ lọc đầu vào (Input Filter)** tại Backend Gateway:
1. **Lọc tin nhắn rác (Noise / Spam Filter)**: Phân tách tin nhắn tán gẫu thông thường (`'CHAT'`) khỏi các yêu cầu lập kế hoạch (`'AGENT_TRIGGER'`).
2. **Ép buộc thông tin cốt lõi (Core Planning Parameters Enforcement)**:
   - Trước khi cho phép kích hoạt AI Agent Worker (OpenAI SDK) để sinh hoặc cập nhật Plan, hệ thống kiểm tra bắt buộc 2 thông tin cốt lõi:
     - **Địa điểm / Điểm đến (`Location / Destination`)**: Không được rỗng (ví dụ: *"Đà Nẵng"*, *"Đà Lạt"*, *"Hà Nội"*).
     - **Thời gian / Ngày đi (`Date / Date Range`)**: Phải xác định rõ ngày bắt đầu và kết thúc (`start_date`, `end_date` hoặc số ngày $N$).
   - Nếu tin nhắn yêu cầu lập lịch trình nhưng thiếu một trong hai thông tin này, Gateway trả về phản hồi yêu cầu người dùng cung cấp thêm thông tin (hoặc mở Modal thu thập thông tin nhanh), **tuyệt đối không chuyển tác vụ sang AI Worker** khi chưa đủ điều kiện đầu vào.
