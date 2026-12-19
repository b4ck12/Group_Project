# 👤 Person 6 — Đinh Tiến Luân (Cyber Security & DevOps Engineer)

> **Người phụ trách**: **Đinh Tiến Luân**  
> **Sở hữu**: Hạ tầng Multi-Cloud (Vercel Edge CDN, Render Web Service & Worker, Supabase PostgreSQL 16 + Supavisor pooler port 6543, Upstash Redis), CI/CD GitHub Actions, Cấu hình Keep-Alive ping `/api/healthz`, OpenTelemetry Distributed Tracing, Supabase RLS Audit, Pentest OWASP Top 10, Grounding Benchmark (100 Prompts Test) và Locust Concurrency Stress Test.  
> **Quy định tracking bắt buộc**: Sau khi hoàn thành code và test mỗi task, đổi `[ ]` thành `[x]` kèm link PR, ngày hoàn thành và cập nhật tài liệu kỹ thuật tương ứng theo [post-task-documentation.md](../01-workflow/post-task-documentation.md).

---

## 📊 Progress Tracker

| Sprint | Số Tasks | Đã hoàn thành | Trạng thái |
|:---:|:---:|:---:|:---:|
| **Sprint 0** | 3 Tasks | 3/3 | ✅ Done |
| **Sprint 1** | 3 Tasks | 3/3 | ✅ Done |
| **Sprint 2** | 1 Task | 1/1 | ✅ Done |
| **Sprint 3** | 0 Tasks (Hỗ trợ Tracing & Chaos Test) | 0/0 | ✅ Done |
| **Sprint 4** | 4 Tasks | 4/4 | ✅ Done |
| **Tổng cộng** | **11 Tasks** | 11/11 | ✅ Done |

---

## 🛠️ Detailed Sprint Backlog

### Sprint 0 — Local Infrastructure & CI Pipeline
- [X] **`TASK-006`** **Docker Compose & Môi Trường Phát Triển Cục Bộ**
  - **Mục tiêu**: Khởi động PostgreSQL 15, Redis 7 và FastAPI server cục bộ.
  - **Target Files**: `docker-compose.yml`, `backend/Dockerfile`, `.env.example`
  - **Acceptance Criteria**: `docker compose up -d` khởi chạy thành công toàn bộ service với health check pass.
  - **Docs & Tracking**: Cập nhật `.env.example` + tick `[x]`.
- [X] **`TASK-007`** **GitHub Actions CI Pipeline Setup**
  - **Mục tiêu**: Tự động hóa kiểm tra code quality khi mở PR.
  - **Target Files**: `.github/workflows/ci.yml`
  - **Acceptance Criteria**: Pipeline chạy: `ruff check backend`, `pytest backend`, `pnpm run lint frontend`, `pnpm run test frontend`.
  - **Docs & Tracking**: Cập nhật `docs/01-workflow/git-workflow.md` + tick `[x]`.
- [x] **`TASK-008`** **Pre-commit Hooks & Linter Configuration**
  - **Mục tiêu**: Chặn commit nếu code vi phạm convention.
  - **Target Files**: `.pre-commit-config.yaml`, `backend/pyproject.toml`
  - **Acceptance Criteria**: Chặn commit nếu Ruff hoặc Black phát hiện lỗi format.
  - **Docs & Tracking**: Cập nhật `docs/02-standards/coding-conventions.md` + tick `[x]`.

### Sprint 1 — Security Middlewares, Supabase RLS & Vercel Edge Deploy
- [x] **`TASK-116`** **FastAPI Security Middlewares & Supabase RLS Audit**
  - **Feature**: #6
  - **Target Files**: `backend/app/main.py`, `backend/app/core/config.py`, `backend/app/core/middleware.py`, `backend/tests/test_security_middlewares.py`, `docs/05-security/security-guidelines.md`
  - **Acceptance Criteria**: Cấu hình CORS restricted origins, TrustedHost, security headers, audit chính sách RLS trên Supabase.
  - **Docs & Tracking**: Đã hoàn thành triển khai `CORSMiddleware` (restricted origins/methods/headers), `TrustedHostMiddleware`, pure ASGI `SecurityHeadersMiddleware`, bổ sung unit tests và cập nhật bảng audit RLS cho 10 bảng schema `core` trong `docs/05-security/security-guidelines.md` (branch `feature/TASK-116-security-middlewares-rls`).
- [x] **`TASK-117`** **Auth Security Audit**
  - **Feature**: Security
  - **Target Files**: `backend/app/api/v1/auth.py`, `backend/app/core/security.py`, `backend/app/core/config.py`, `backend/app/core/rate_limit.py`, `backend/tests/test_auth_security_audit.py`
  - **Acceptance Criteria**: Kiểm tra bcrypt cost $\ge 10$, JWT secret length $\ge 32$ chars, rate limit 10 req/min.
  - **Docs & Tracking**: Đã kiểm toán `bcrypt` rounds=12 ($\ge 10$), bổ sung kiểm tra `SECRET_KEY` $\ge 32$ ký tự & JWT algorithm allowlist, gắn rate limit 10 req/phút (Redis + in-memory fallback) cho toàn bộ `/api/v1/auth/*`, bổ sung unit tests và cập nhật mục 7 trong `docs/05-security/security-guidelines.md` (branch `feature/TASK-117-auth-security-audit`).
- [x] **`TASK-118`** **Vercel Edge CDN Deploy Pipeline (Preview + Production)**
  - **Feature**: DevOps
  - **Target Files**: `vercel.json`, `.github/workflows/cd-frontend.yml`, `docs/03-architecture/deployment-guide.md`
  - **Acceptance Criteria**: Deploy tự động khi merge `main`, tự sinh Preview URL cho PR. Smoke test domain Vercel live với zero cold-start.
  - **Docs & Tracking**: Đã tạo `vercel.json` (Vite monorepo build, immutable Edge caching, OWASP headers, SPA rewrites), `.github/workflows/cd-frontend.yml` (tự động build/lint/type-test + Preview PR deploy + Production deploy kèm live HTTP smoke test) và cập nhật `docs/03-architecture/deployment-guide.md` (branch `feature/TASK-118-vercel-cd-pipeline`).

### Sprint 2 — Backend Deploy Pipeline (Render Web Service + Worker)
- [x] **`TASK-216`** **Render Deploy Pipeline & Keep-Alive Ping Setup**
  - **Feature**: DevOps
  - **Target Files**: `render.yaml`, `backend/Dockerfile.prod`, `backend/Dockerfile.worker`, `backend/app/api/healthz.py`, `backend/app/worker.py`, `.github/workflows/cd-backend.yml`, `backend/tests/test_healthz_and_render_deploy.py`
  - **Acceptance Criteria**: Render Blueprint (`render.yaml`) khởi tạo FastAPI web service + AI Agent worker (OpenAI SDK). Endpoint `/api/healthz` phản hồi 200 OK. Thiết lập cron ping 10 phút chống sleep.
  - **Docs & Tracking**: Đã tách module `backend/app/api/healthz.py`, xây dựng `backend/app/worker.py`, hoàn thiện multi-stage `Dockerfile.prod` & `Dockerfile.worker`, `render.yaml`, `.github/workflows/cd-backend.yml` (kèm cron `*/10 * * * *` Keep-Alive ping), bổ sung unit tests và cập nhật `docs/03-architecture/deployment-guide.md` (branch `feature/TASK-216-render-deploy-keepalive`).

### Sprint 4 — Pentest, Grounding Benchmark & Locust Load Testing
- [x] **`TASK-411`** **Input Sanitization & Prompt Injection Defense Audit**
  - **Feature**: Security
  - **Target Files**: `backend/app/core/sanitization.py`, `backend/app/schemas/chat.py`, `backend/app/schemas/plan.py`, `backend/app/schemas/event.py`, `backend/app/ai_agents/state_machine.py`, `backend/tests/test_input_sanitization_and_prompt_defense.py`
  - **Acceptance Criteria**: Kiểm tra làm sạch dữ liệu đầu vào qua Pydantic v2 và bleach; kiểm thử các câu lệnh jailbreak prompt.
  - **Docs & Tracking**: Đã thêm `bleach>=6.1.0`, xây dựng `backend/app/core/sanitization.py` (làm sạch HTML/XSS + phát hiện 5 nhóm Prompt Injection/Jailbreak Việt-Anh), tích hợp vào Pydantic v2 schemas & `TwoPhaseStateMachine.run()`, bổ sung 21 test cases và cập nhật Mục 3 trong `docs/05-security/security-guidelines.md` (branch `feature/TASK-411-input-sanitization-prompt-defense`).
- [x] **`TASK-412`** **OpenTelemetry Distributed Tracing Setup**
  - **Feature**: #42
  - **Target Files**: `backend/app/core/telemetry.py`, `backend/app/main.py`, `backend/app/core/database.py`, `backend/app/core/redis_events.py`, `backend/app/worker.py`, `backend/app/services/room_socket_manager.py`, `backend/tests/test_telemetry.py`
  - **Acceptance Criteria**: Đo lường và trực quan hóa độ trễ qua các chặng Gateway $\rightarrow$ Redis $\rightarrow$ AI Worker $\rightarrow$ DB $\rightarrow$ WebSocket.
  - **Docs & Tracking**: Đã cài đặt OpenTelemetry SDK + OTLP/HTTP exporter, xây dựng `backend/app/core/telemetry.py` (`TracingMiddleware`, W3C `traceparent` propagation, `instrument_sqlalchemy_engine`), gắn span xuyên suốt 5 chặng Gateway/DB/Redis/AI Worker/WebSocket, bổ sung test end-to-end với `InMemorySpanExporter` và cập nhật Mục 7 trong `docs/03-architecture/system-architecture.md` (branch `feature/TASK-412-opentelemetry-tracing`).
- [x] **`TASK-413`** **Grounding Benchmark Verification (100 Prompts Test)**
  - **Feature**: AI Evaluation
  - **Target Files**: `backend/tests/evaluation/grounding_benchmark.py`, `backend/tests/test_grounding_benchmark.py`, `docs/02-standards/testing-guide.md`
  - **Acceptance Criteria**: Chạy script 100 prompts tự động qua Google Places API; đạt tỷ lệ xác thực $\ge 98\%$ và **0% địa điểm ảo**.
  - **Docs & Tracking**: Đã xây dựng `backend/tests/evaluation/grounding_benchmark.py` (100 prompts x 5 thành phố = 300 POIs + 20 mẫu đối kháng giả lập, hỗ trợ cả `--live` Google Places/OSM và offline deterministic CI qua `MapVerifierService`), đạt 100% xác thực ($\ge 98\%$) và 0% địa điểm ảo, bổ sung pytest suite và cập nhật `docs/02-standards/testing-guide.md` (branch `feature/TASK-413-grounding-benchmark`).
- [x] **`TASK-414`** **Locust Load Stress Test & Multi-Cloud Production Release**
  - **Feature**: Evaluation & DevOps
  - **Target Files**: `backend/tests/load_test/locustfile.py`, `backend/tests/test_load_test_suite.py`, `backend/requirements-dev.txt`, `docs/03-architecture/deployment-guide.md`
  - **Acceptance Criteria**: Giả lập 50--100 CCU trong 10--20 phòng trên môi trường production thật (Vercel + Render + Supabase + Upstash); duy trì thông lượng 150--250 req/s, tỷ lệ lỗi $< 0.5\%$, bộ nhớ worker $\le 512$\,MB RAM.
  - **Docs & Tracking**: Đã thêm `locust>=2.31.0`, xây dựng `backend/tests/load_test/locustfile.py` (50--100 CCU trong 10--20 phòng, tích hợp W3C `traceparent` và SLA gate `<0.5%` lỗi / `150--250 req/s` / `<=512 MB RAM`), bổ sung test tự động 50-CCU concurrency tại `backend/tests/test_load_test_suite.py` và cập nhật Mục 6 trong `docs/03-architecture/deployment-guide.md` (branch `feature/TASK-414-locust-load-test`).
