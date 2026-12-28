# 🚢 Deployment Guide — Multi-Cloud Production Architecture
## Dự án: TripMate AI — Intelligent Group Activity & Travel Planning Platform

> Tài liệu hướng dẫn triển khai sản phẩm thực tế trên 4 nền tảng đám mây phối hợp: **Vercel** (Frontend Edge), **Render** (FastAPI Web Service & AI Agent Worker), **Supabase** (PostgreSQL 16 + Supavisor Pooler), và **Upstash Redis** (Serverless Streams & Cache), bám sát 100% Mục 4.3 trong Technical Proposal.

---

## ☁️ 1. Tổng Quan Kiến Trúc Triển Khai Đám Mây (Multi-Cloud Distribution)

```
[GitHub Repository: b4ck12/Group_Project]
  │
  ├── merge 'main' ──► GitHub Actions CI/CD Pipeline
  │                         │
  │                         ├──► 1. Vercel Global Edge CDN (Frontend React 19 + Vite SPA)
  │                         │       • Zero Cold-Start Edge Network
  │                         │       • VITE_API_BASE_URL trỏ về Render Gateway
  │                         │
  │                         ├──► 2. Render.com Web Service (FastAPI Gateway)
  │                         │       • REST Endpoints & WebSocket Room Server
  │                         │       • Keep-Alive Anti-Sleep Ping (/api/healthz)
  │                         │
  │                         └──► 3. Render.com Background Worker (AI Agent - OpenAI SDK)
  │                                 • DeepSeek-V4 Reasoning Engine (RAM <= 512MB)
  │                                 • Consumer Group đọc Redis Streams
  │
  └── Dịch Vụ Đám Mây Managed BaaS:
        ├── 4. Supabase: PostgreSQL 16 + pgvector + Supavisor Pooler (Port 6543, Transaction Mode)
        └── 5. Upstash: Serverless Redis 7 (Redis Streams + Redis Pub/Sub + L2 Cache)
```

| Tầng kiến trúc | Nền tảng Cloud | Loại dịch vụ | Cơ chế kích hoạt / Vận hành |
|---|---|---|---|
| **Frontend** | **Vercel** | Global Edge CDN | Tự động build và deploy khi merge `main`; tự sinh Preview URL cho mỗi PR. |
| **Backend Gateway** | **Render.com** | Web Service (Docker) | FastAPI ASGI app, phục vụ REST & WebSocket, cron ping chống sleep `/api/healthz`. |
| **AI Worker** | **Render.com** | Background Worker | Chạy tiến trình Python AsyncIO + OpenAI SDK tiêu thụ tác vụ từ Redis Streams. |
| **Database** | **Supabase** | Managed PostgreSQL 16 | Cung cấp Supavisor pooler (port 6543) và Supabase Auth. |
| **Queue & Cache** | **Upstash** | Serverless Redis 7 | Hàng đợi Redis Streams và kênh phát sóng Redis Pub/Sub. |

---

## 🌐 2. Frontend Deployment — Vercel Edge CDN (TASK-118)

### 2.1. Cấu hình `vercel.json` (Monorepo Root)
File [vercel.json](../../vercel.json) nằm tại thư mục gốc repo, cấu hình Vercel build trực tiếp thư mục `frontend/` bằng `npm` (Node 22), cache bất biến 1 năm cho `/assets/*`, gắn HTTP security headers ở tầng Edge và rewrite toàn bộ SPA routes về `/index.html`:

```json
{
  "$schema": "https://openapi.vercel.sh/vercel.json",
  "framework": "vite",
  "installCommand": "cd frontend && npm ci",
  "buildCommand": "cd frontend && npm run build",
  "outputDirectory": "frontend/dist",
  "headers": [
    {
      "source": "/assets/(.*)",
      "headers": [
        {
          "key": "Cache-Control",
          "value": "public, max-age=31536000, immutable"
        }
      ]
    },
    {
      "source": "/(.*)",
      "headers": [
        { "key": "X-Content-Type-Options", "value": "nosniff" },
        { "key": "X-Frame-Options", "value": "DENY" },
        { "key": "Referrer-Policy", "value": "strict-origin-when-cross-origin" },
        { "key": "Permissions-Policy", "value": "geolocation=(), microphone=(), camera=()" }
      ]
    }
  ],
  "rewrites": [
    {
      "source": "/(.*)",
      "destination": "/index.html"
    }
  ]
}
```

### 2.2. Pipeline Tự Động Hóa (`.github/workflows/cd-frontend.yml`)
Workflow [cd-frontend.yml](../../.github/workflows/cd-frontend.yml) triển khai theo 3 job:
1. **`build-and-verify`** (chạy trên mọi PR và push vào `main` có thay đổi `frontend/**`, `vercel.json` hoặc workflow):
   - Validate schema `vercel.json`, cài `npm ci`, chạy `npm run lint` (`oxlint`), `npm run test:types`, `npm run build` (`tsc -b && vite build`), kiểm tra `frontend/dist/index.html` và `frontend/dist/assets`.
2. **`deploy-preview`** (tự động khi mở/cập nhật PR):
   - `vercel pull --environment=preview` → `vercel build` → `vercel deploy --prebuilt`.
   - Tự động chạy **Smoke Test** (HTTP `200 OK`, TTFB, header `X-Content-Type-Options: nosniff`) và comment trực tiếp Preview URL lên Pull Request.
3. **`deploy-production`** (tự động khi merge vào `main` hoặc chạy tay qua `workflow_dispatch`):
   - `vercel pull --environment=production` → `vercel build --prod` → `vercel deploy --prebuilt --prod`.
   - Tự động chạy **Smoke Test Production** kiểm tra HTTP `200 OK` tại `/` và SPA route `/rooms/smoke-check`, đo TTFB (zero cold-start Edge CDN) và cập nhật URL lên GitHub Environment `production`.

### 2.3. Thiết Lập GitHub Secrets & Biến Môi Trường Vercel
1. **Liên kết dự án một lần (để lấy Org ID & Project ID)**:
   ```bash
   npx vercel login
   npx vercel link
   # Đọc orgId và projectId trong file .vercel/project.json (không commit thư mục .vercel/)
   ```
2. **Khai báo 3 GitHub Repository Secrets** (`Settings → Secrets and variables → Actions → Secrets`):
   - `VERCEL_TOKEN`: Personal Access Token tạo tại Vercel Dashboard → Account Settings → Tokens.
   - `VERCEL_ORG_ID`: `orgId` từ `.vercel/project.json`.
   - `VERCEL_PROJECT_ID`: `projectId` từ `.vercel/project.json`.
   > *(Nếu chưa cấu hình 3 secrets này, `build-and-verify` vẫn chạy và pass bình thường; các job deploy sẽ ghi `::notice::` hướng dẫn cấu hình mà không làm đỏ PR.)*
3. **Biến Môi Trường Frontend** (khai báo trên Vercel Dashboard & GitHub Actions Variables, đồng bộ với `frontend/.env.example`):
   - `VITE_API_BASE_URL`: `https://tripmate-gateway.onrender.com/api/v1`
   - `VITE_WS_BASE_URL`: `wss://tripmate-gateway.onrender.com/ws`
   - `VITE_USE_MOCK`: `false` (đặt `true` nếu cần chạy demo MSW độc lập không có backend)
   - `VITE_GOOGLE_CLIENT_ID`: Google OAuth Web Client ID (tùy chọn cho Google Sign-In)
   > **Lưu ý bảo mật**: Không đặt bất kỳ secret backend nào (`DATABASE_URL`, `SECRET_KEY`, `DEEPSEEK_API_KEY`) vào biến `VITE_*` vì mọi biến `VITE_*` đều được bundle công khai xuống trình duyệt.

---

## ⚙️ 3. Backend Gateway & AI Worker Deployment — Render.com (TASK-216)

### 3.1. Blueprint Cấu Hình `render.yaml` & Dockerfiles Production
File [render.yaml](../../render.yaml) tại thư mục gốc khởi tạo đồng bộ 2 Docker service trên Render (region `singapore`):
1. **`tripmate-gateway`** (`type: web`, [Dockerfile.prod](../../backend/Dockerfile.prod)):
   - Multi-stage Python 3.11-slim, chạy non-root user (`appuser`), bật `--proxy-headers --forwarded-allow-ips='*'` và lắng nghe biến `$PORT` của Render.
   - `healthCheckPath: /api/healthz` trỏ tới [healthz.py](../../backend/app/api/healthz.py) — phản hồi HTTP `200 OK` tức thì (không truy vấn DB), kèm trạng thái Redis, `environment` và `timestamp`.
   - Biến môi trường bảo mật: `SECRET_KEY` dùng `generateValue: true` ($\ge 32$ ký tự), `ALLOWED_HOSTS="*.onrender.com,localhost,127.0.0.1"`, `FRONTEND_URL`/`CORS_ORIGINS` trỏ domain Vercel.
2. **`tripmate-ai-worker`** (`type: worker`, [Dockerfile.worker](../../backend/Dockerfile.worker)):
   - Chạy tiến trình AsyncIO [worker.py](../../backend/app/worker.py) (`python -m app.worker`), lắng nghe Redis Streams `ai:tasks` qua Consumer Group `tripmate-ai-workers`, tối ưu bộ nhớ $\le 512$\,MB RAM.
   - Chia sẻ chung `SECRET_KEY` từ `tripmate-gateway` qua `fromService`.
3. **Môi trường Local Docker Compose ([docker-compose.yml](../../docker-compose.yml))**:
   - Khởi chạy đồng bộ 4 service `postgres`, `redis`, `backend` (FastAPI uvicorn) và `worker` (`python -m app.worker`) để kiểm thử trọn luồng Gateway -> Redis Streams `ai:tasks` -> AI Worker -> Redis Pub/Sub `plan:updated` -> WebSocket trên máy cục bộ.

### 3.2. Pipeline CD & Anti-Sleep Keep-Alive Ping (`.github/workflows/cd-backend.yml`)
Workflow [cd-backend.yml](../../.github/workflows/cd-backend.yml) gồm 3 job:
1. **`verify-backend`** (chạy trên PR và push vào `main`):
   - Chạy `ruff check .`, `pytest`, kiểm tra hợp lệ `render.yaml`, và build thử cả `backend/Dockerfile.prod` lẫn `backend/Dockerfile.worker` để phát hiện lỗi image trước khi merge.
2. **`deploy-render`** (khi merge `main` hoặc `workflow_dispatch`):
   - Kích hoạt `RENDER_DEPLOY_HOOK_URL` (và tùy chọn `RENDER_WORKER_DEPLOY_HOOK_URL`), sau đó chạy post-deploy smoke test `GET ${RENDER_BACKEND_URL}/api/healthz` kiểm tra HTTP `200 OK`.
   - *(Nếu chưa khai báo secret `RENDER_DEPLOY_HOOK_URL`, workflow chỉ ghi `::notice::` — chế độ `autoDeploy: true` của Render Blueprint vẫn tự hoạt động độc lập.)*
3. **`keep-alive-ping`** (chạy định kỳ **mỗi 10 phút** theo lịch `cron: "*/10 * * * *"`):
   - Tự động gửi HTTP GET tới `${RENDER_BACKEND_URL}/api/healthz` nhằm giữ container Render Free Tier luôn nóng, chống ngủ đông sau 15 phút không có traffic.
   - **Dự phòng song song (tùy chọn)**: Có thể bổ sung thêm monitor trên **cron-job.org** hoặc **UptimeRobot** ping cùng URL `https://tripmate-gateway.onrender.com/api/healthz` mỗi 10 phút.

### 3.3. Biến & Secrets Cần Khai Báo Trên GitHub (khi kết nối Render thật)
- **GitHub Repository Variables**:
  - `RENDER_BACKEND_URL`: URL công khai của Web Service trên Render (VD: `https://tripmate-gateway.onrender.com`).
- **GitHub Repository Secrets**:
  - `RENDER_DEPLOY_HOOK_URL`: Deploy Hook URL của `tripmate-gateway` (Render Dashboard → Service → Settings → Deploy Hook).
  - `RENDER_WORKER_DEPLOY_HOOK_URL` *(tùy chọn)*: Deploy Hook URL của `tripmate-ai-worker`.

---

## 🗄️ 4. Supabase & Upstash Redis Setup

### 4.1. Supabase Database Configuration
1. **Bật Tiện Ích Mở Rộng**: Vào Supabase Dashboard $\rightarrow$ Database $\rightarrow$ Extensions $\rightarrow$ Bật `pgvector` và `uuid-ossp`.
2. **Khởi Tạo Schema Phân Lập**:
   ```sql
   CREATE SCHEMA IF NOT EXISTS core;
   CREATE SCHEMA IF NOT EXISTS checkpoints;
   CREATE SCHEMA IF NOT EXISTS vectors;
   ```
3. **Chạy Migration**: Chạy Alembic trỏ vào Direct Connection URL (port 5432):
   ```bash
   poetry run alembic upgrade head
   ```
4. **Cấu Hình Supavisor Pooler**: Sử dụng Transaction Mode tại port 6543 cho chuỗi kết nối runtime trong ứng dụng.

### 4.2. Upstash Redis Configuration
1. Tạo một Redis Database tại region **ap-southeast-1 (Singapore)** để tối ưu độ trễ với Render và Supabase.
2. Lấy chuỗi kết nối dạng TLS: `rediss://default:[PASSWORD]@[HOST]:6379`.
3. Kiểm tra kết nối Redis Streams qua CLI: `XADD test_stream * test "connection"`.

---

## 🧪 5. Quy Trình Kiểm Chứng Sau Triển Khai (Production Smoke Test)

Trước khi nghiệm thu sản phẩm hoặc demo chính thức, bắt buộc hoàn thành checklist 6 điểm:

1. [ ] **Health Check Gateway**: Truy cập `https://tripmate-gateway.onrender.com/api/healthz` trả về `200 OK`.
2. [ ] **Frontend CDN**: Truy cập domain Vercel load mượt mà, không có lỗi console runtime, SSL hợp lệ.
3. [ ] **Kết Nối WebSocket**: Mở Room Chat, kiểm tra kết nối WebSocket (`WSS`) duy trì ổn định, phản hồi ACK `< 80$\,ms.
4. [ ] **Luồng Đồng Thuận End-to-End**: Thử nghiệm luồng tạo phòng $\rightarrow$ chat mong muốn $\rightarrow$ Macro Lock $\rightarrow$ Stop Voting $\rightarrow$ 1-Click Swap $\rightarrow$ Final Lock $\rightarrow$ Xuất PDF.
5. [ ] **Kháng Lỗi AI Fallback**: Thử nghiệm tắt tạm thời API DeepSeek, xác nhận hệ thống tự động fallback sang GPT-4o / Claude mà không làm rớt phiên làm việc.
6. [ ] **Kiểm Tra Rò Rỉ Secret**: Quét toàn bộ repository bảo đảm không có file `.env` hoặc API key thật bị lộ trên Git.

---

## 🔥 6. Kiểm Thử Chịu Tải Locust & Nghiệm Thu Multi-Cloud (TASK-414)

### 6.1. Kịch Bản Giả Lập (`backend/tests/load_test/locustfile.py`)
File [locustfile.py](../../backend/tests/load_test/locustfile.py) mô phỏng tải đồng thời **50--100 CCU** phân bổ trên **10--20 phòng lập kế hoạch** (`load_room_pool()` mặc định 15 phòng hoặc truyền danh sách thật qua `LOAD_TEST_EVENT_IDS`) kèm W3C `traceparent` để theo dõi trực tiếp trên OpenTelemetry:

- **`TripMateGatewayUser`** (`weight=3`, `wait_time=0.2..0.55s`):
  - `GET /api/healthz` (xác minh HTTP `200` + header `X-Trace-ID`).
  - `GET /api/v1/places/search` (đo hiệu quả Upstash Redis L2 Cache & PyBreaker).
  - `GET/POST /api/v1/events/{id}/chat`, `POST .../vote`, `GET .../checklist` (khi truyền `LOAD_TEST_AUTH_TOKEN` và IDs phòng/kế hoạch thật).
- **`TripMateHealthProbeUser`** (`weight=1`, `wait_time=0.15..0.35s`):
  - Mô phỏng probe liên tục từ Edge CDN / Uptime monitor tới `/api/v1/healthz` và `/`.

### 6.2. Lệnh Thực Thi Locust Trên Môi Trường Production (Render + Vercel + Supabase + Upstash)
```bash
cd backend

# 1. Chạy 100 CCU (ramp-up 10 user/giây) trong 5 phút ở chế độ headless kèm kiểm soát SLA nghiêm ngặt:
LOAD_TEST_STRICT_SLA=true locust -f tests/load_test/locustfile.py \
  --headless -u 100 -r 10 -t 5m \
  --host https://tripmate-gateway.onrender.com \
  --csv reports/locust_prod

# 2. Chạy kịch bản đầy đủ có xác thực JWT trong 15 phòng thật:
LOAD_TEST_AUTH_TOKEN="<bearer-jwt>" \
LOAD_TEST_EVENT_IDS="evt_1,evt_2,...,evt_15" \
locust -f tests/load_test/locustfile.py --headless -u 50 -r 10 -t 3m \
  --host https://tripmate-gateway.onrender.com
```

### 6.3. Bảng Tiêu Chí SLA & Kiểm Chứng Tự Động Trong CI
| Chỉ số nghiệm thu | Ngưỡng mục tiêu (Proposal 5.2.2) | Cơ chế kiểm soát (`locustfile.py` & `test_load_test_suite.py`) |
|---|---|---|
| **Số người dùng đồng thời (CCU)** | 50--100 CCU trong 10--20 phòng | `load_room_pool()` (10--20 phòng) + `TripMateGatewayUser` / `TripMateHealthProbeUser` |
| **Thông lượng (Throughput)** | 150--250 req/s | `evaluate_sla_metrics(min_rps=150.0)` tự chấm điểm trên `events.quitting` |
| **Tỷ lệ lỗi (Error Rate)** | $< 0.5\%$ | `MAX_ERROR_RATE = 0.005`; bật `LOAD_TEST_STRICT_SLA=true` sẽ trả exit code `1` nếu vượt ngưỡng |
| **Bộ nhớ AI Worker** | $\le 512$\,MB RAM | `MAX_WORKER_MEMORY_MB = 512.0`; bài test 50-CCU nội bộ (500 requests đồng thời) đạt `0%` lỗi và peak heap $\ll 512$\,MB |
