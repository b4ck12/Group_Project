# CHECKING REPORT — PHÂN CÔNG RÀ SOÁT & NGHIỆM THU BÁO CÁO (6 THÀNH VIÊN)

Tài liệu phân công chi tiết cho 6 thành viên nhóm **TripMate AI** rà soát chéo toàn bộ báo cáo tại thư mục `report/` (`main.tex`, `chapters/*.tex`, `report_outline.md`, `MEDIA_MANIFEST.md`, `style-sheet.md`, `references.bib`) nhằm đảm bảo **100% khớp mã nguồn thực tế**, đủ số liệu/hình ảnh/sơ đồ và đúng chuẩn học thuật USTH ICT trước khi xuất PDF nộp hội đồng.

---

## 1. Bảng phân công tổng quan (Owner & Cross-Reviewer)

| STT | Thành viên | Vai trò kỹ thuật chính | Phụ trách rà soát chính (Primary Owner) | Kiểm chéo (Cross-Reviewer) |
|:---:|---|---|---|---|
| 1 | **Tạ Quang Huy** | Backend Core & AI Integration | Ch. 3 (`3.3`–`3.4`), Ch. 4 (`4.2`, `4.3`), Ch. 5 (`5.1`, `5.5`), Phụ lục `A.2` | Nguyễn Tùng Dương |
| 2 | **Hà Đăng Huy** | Backend Platform & Frontend Core | Ch. 2 (`2.3`), Ch. 4 (`4.5`), Ch. 5 (`5.4` — Map/OSRM), Ch. 6 (`6.5` — Map/Auth) | Phạm Đình Ánh Dương |
| 3 | **Phạm Đình Ánh Dương** | Backend Services & Realtime Platform | Ch. 3 (`3.1.1`, `3.1.2`, `3.1.4`), Ch. 5 (`5.2`, `5.4` — Export `fpdf2`/`.ics` & History), Ch. 6 (`6.2`) | Tạ Quang Huy |
| 4 | **Nguyễn Minh Đức** | Frontend AI Experience & Growth UI | Front Matter (`00-*`), Ch. 1, Ch. 2 (`2.4`), Ch. 4 (`4.5`), Ch. 6 (`6.5` Visual Results), Ch. 7, `style-sheet.md` | Hà Đăng Huy |
| 5 | **Nguyễn Tùng Dương** | AI Agent Lead (DeepSeek & Grounding) | Ch. 2 (`2.2`), Ch. 3 (`3.1.3`), Ch. 4 (`4.4`), Ch. 5 (`5.3`), Ch. 6 (`6.3`, `6.7`), `references.bib` (AI papers) | Tạ Quang Huy |
| 6 | **Đinh Tiến Luân** | DevOps & Cyber Security Engineer | Ch. 2 (`2.1`), Ch. 3 (`3.2` NFRs), Ch. 4 (`4.1`), Ch. 6 (`6.1`, `6.4`, `6.6`), Phụ lục `A.1`, `A.3` | Nguyễn Minh Đức |

---

## 2. Hướng dẫn đọc và kiểm tra báo cáo

### 2.1. Thứ tự đọc để nắm nhanh toàn bộ khung báo cáo
Mỗi thành viên nên đọc theo đúng thứ tự dưới đây (khoảng 10–15 phút) trước khi bắt đầu kiểm tra phần mình phụ trách:

1. **`report/report_outline.md`** — Đọc đầu tiên để nắm mạch lập luận xuyên suốt 7 chương, bảng ánh xạ mục tiêu (`Ch. 1` <-> `Ch. 3` <-> `Ch. 6` <-> `Ch. 7`), nội dung dự kiến từng mục và vị trí hình/bảng.
2. **`report/style-sheet.md`** — Đọc để thống nhất thuật ngữ (một khái niệm một tên gọi), quy tắc văn phong tiếng Anh học thuật giống người, quy tắc caption/đơn vị/trích dẫn.
3. **`report/MEDIA_MANIFEST.md`** — Xem nhanh danh sách logo, sơ đồ nào **đã có sẵn** trong repo và sơ đồ/ảnh nào **cần vẽ hoặc chụp mới**.
4. **`report/main.tex` và `report/chapters/*.tex`** — Mở đúng file chương mình được giao ở Mục 3. Ở giai đoạn khung, mỗi mục chứa dòng `% CONTENT:` (nhiệm vụ của mục) và các thẻ mở `% ###iS`, `% ###Fig`, `% ###Tab`, `% ###Data` đánh dấu chỗ còn thiếu.
5. **`report/references.bib`** — Kiểm tra hoặc bổ sung nguồn trích dẫn chuẩn IEEE cho các khẳng định kỹ thuật/nghiên cứu trong chương của mình.

### 2.2. Cách mở và biên dịch thử LaTeX để đọc dạng PDF
- **Trên Overleaf (khuyến nghị cho cả nhóm)**: Upload toàn bộ thư mục `report/` cùng các ảnh liên kết từ `diag/` và `backend/app/ai_agents/diagrams/` (hoặc copy các ảnh đó vào `report/figures/`), chọn compiler `pdfLaTeX`, chạy `main.tex`. Khi chỉ muốn xem nhanh 1 chương đang sửa, bỏ dấu `%` ở dòng `\includeonly{chapters/0x-...}` trong `main.tex` (nhớ comment lại trước khi xuất bản đầy đủ).
- **Trên máy local (nếu đã cài TeX Live / MiKTeX)**:
  ```powershell
  cd D:\LT\Group_Project\report
  pdflatex main.tex
  biber main
  pdflatex main.tex
  pdflatex main.tex
  ```
  Chạy `pdflatex` 2 lần cuối để cập nhật đầy đủ số trang mục lục, `\cref{...}` và trích dẫn `[1], [2]`.

### 2.3. Cách kiểm tra đối chiếu giữa báo cáo và mã nguồn thật
Không dựa vào `docs/` cũ hay `proposal.tex` để xác nhận chi tiết kỹ thuật; đối chiếu trực tiếp với code hiện tại trên nhánh `feat/curation-time-category-osrm-guards`:

| Hạng mục kiểm tra | Nơi mở đối chiếu trong repo | Lệnh kiểm tra nhanh (PowerShell) |
|---|---|---|
| Số bảng & schema CSDL | `backend/app/models/*.py` | `Select-String -Path backend\app\models\*.py -Pattern "__tablename__\|schema="` |
| Enum quyền & `InvitePolicy` | `backend/app/models/enums.py` | Đọc trực tiếp class `EventRole`, `SystemRole`, `InvitePolicy`, `PlanStatus`, `StopStatus` |
| Danh sách Router `/api/v1/*` | `backend/app/main.py` | `Select-String -Path backend\app\main.py -Pattern "include_router"` |
| Danh sách Tool & Toolkit AI | `backend/app/ai_agents/toolkits.py`, `backend/app/worker.py`, `backend/app/api/v1/ai.py` | `Select-String -Path backend\app\ai_agents\toolkits.py -Pattern "def build_.*_tool"` |
| Thư viện & phiên bản thật | `backend/requirements.txt`, `frontend/package.json` | Đối chiếu từng tên thư viện/version trước khi ghi vào Bảng `2.3` |
| Số lượng file kiểm thử & harness | `backend/tests/`, `frontend/src/types/__tests__/` | `(Get-ChildItem backend\tests -Filter "test_*.py").Count` |
| Pipeline CI/CD & triển khai | `.github/workflows/*.yml`, `render.yaml`, `vercel.json`, `backend/Dockerfile.*` | Đọc các job, build command và healthcheck path thực tế |

### 2.4. Cách ghi chú lỗi, sửa bài và kiểm chéo (Cross-Review)
1. **Khi thấy nội dung lệch với code hoặc thiếu bằng chứng**: Ghi chú trực tiếp ngay tại dòng tương ứng trong file `.tex` bằng comment `% REVIEW(<tên>): <mô tả lỗi & file code đối chiếu>`, hoặc mở comment/PR trên Git để Owner sửa.
2. **Khi kiểm tra số liệu**: Mọi con số (latency, RAM, test pass rate, grounding rate) phải có log hoặc ảnh chụp chạy thật đính kèm; tuyệt đối không giữ số liệu ước lượng từ `proposal.tex` như thể là kết quả đo thực tế.
3. **Khi kiểm tra hình ảnh & bảng biểu**:
   - Đọc caption xem có tự giải thích được nội dung và điều kiện đo hay chưa (không cần đoán).
   - Xác nhận caption của **hình nằm phía dưới**, caption của **bảng nằm phía trên**.
   - Xác nhận mọi hình/bảng đều có `\label{fig:...}` / `\label{tab:...}` và được nhắc trong văn bản bằng `\cref{...}`.
4. **Sau khi sửa xong phần mình phụ trách**: Cập nhật trạng thái ở bảng `report/MEDIA_MANIFEST.md` (nếu có thêm ảnh/sơ đồ), tick các ô `[x]` ở Mục 3 và báo cho **Cross-Reviewer** tương ứng (xem Mục 1) đọc chéo một lượt.

---

## 3. Checklist rà soát chi tiết theo từng thành viên

### 3.1. Tạ Quang Huy — Database, Core APIs, Consensus & WebSocket
**File phụ trách**: `03-system-analysis.tex` (`3.3`–`3.4`), `04-system-design.tex` (`4.2`, `4.3`), `05-implementation.tex` (`5.1`, `5.5`), `a-appendix.tex` (`A.2`).

- [ ] **Đối chiếu CSDL (`4.2`)**: Kiểm tra chính xác **17 bảng trên 2 schema** (`core`: 16 bảng, `checkpoints`: 1 bảng `agent_checkpoints`), xác nhận **không còn** nhắc nhầm schema `vectors`/`pgvector` hay bảng `plan_history_snapshots` trong phần đã triển khai.
- [ ] **Đối chiếu ERD (`fig:erd`)**: Vẽ/rà soát `figures/fig-4-2-erd.png` đủ khóa chính, khóa ngoại, quan hệ `core.plans.parent_plan_id` và `core.plan_stops.replaced_by_stop_id`.
- [ ] **Đối chiếu Router & WebSocket (`4.3`, `5.5`, `A.2`)**: Khớp đúng **17 router `/api/v1/*`** trong `backend/app/main.py` + `/api/healthz` và 2 kênh WebSocket (`/ws/rooms/{room_id}`, `/ws/user`).
- [ ] **Đối chiếu Use Case & RBAC (`3.3`, `3.4`)**: Rà soát `diag/USECASE.png` và bảng RBAC khớp đúng enum `EventRole` (`HOST`/`MEMBER`) và `SystemRole` (`USER`/`ADMIN`).
- [ ] **Sơ đồ cần giao/duyệt**: `diag/USECASE.png`, `diag/REALTIME CHAT.png`, `figures/fig-4-2-erd.png`, `figures/fig-5-1-module-dependency.png`.

### 3.2. Hà Đăng Huy — External Travel APIs, Map, Cache & Core Frontend
**File phụ trách**: `02-background-related-work.tex` (`2.3`), `04-system-design.tex` (`4.5`), `05-implementation.tex` (`5.4` phần Map/OSRM), `06-evaluation-results.tex` (`6.5` phần Map/Auth).

- [ ] **Đối chiếu Tech Stack (`2.3`)**: Kiểm tra đúng phiên bản thực tế từ `backend/requirements.txt` và `frontend/package.json` (React 19.2, TypeScript 6, Vite 8, Tailwind 3.4, Zustand 5, TanStack Query 5, Leaflet 1.9, MSW 2.15, `curl_cffi`, `PyBreaker`).
- [ ] **Đối chiếu External Providers & Cache (`4.1`, `5.3`, `5.4`)**: Xác nhận mô tả đúng luồng `GG_Place` (`gmaps_adapter.py`) + Google Places + OSM Nominatim, OSRM matrix + Haversine fail-open, Weather (OpenWeatherMap + Open-Meteo), Currency (ExchangeRate-API + `open.er-api.com`), Flight (`plane_ticket`), và Redis L2 cache TTL.
- [ ] **Đối chiếu Bản đồ Leaflet (`5.4`)**: Xác nhận mô tả đúng `MapPanel.tsx`, guard chống lỗi `flyTo` khi viewport ẩn và hiển thị route/pins.
- [ ] **Sơ đồ & Ảnh cần giao/duyệt**: `figures/fig-2-3-tech-stack-layers.png`, `figures/fig-6-3-ui-landing-auth.png`.

### 3.3. Phạm Đình Ánh Dương — Auth/OTP/OAuth2, InvitePolicy, Export & Services
**File phụ trách**: `03-system-analysis.tex` (`3.1.1`, `3.1.2`, `3.1.4`), `05-implementation.tex` (`5.2`, `5.4` phần Export/History), `06-evaluation-results.tex` (`6.2`).

- [ ] **Đối chiếu Auth & OAuth2 (`3.1.1`, `5.2`)**: Kiểm tra mô tả đúng JWT Access/Refresh cookie rotation, 6-digit Email OTP verification/reset (`email_service.py`), Google & Facebook OAuth2 (`core/oauth.py`).
- [ ] **Đối chiếu InvitePolicy & Social (`3.1.2`, `5.2`)**: Xác nhận chỉ ghi đúng **3 giá trị enum thật** (`APPROVAL_REQUIRED`, `FRIENDS_AUTO`, `INSTANT`), bỏ hoàn toàn các tên cũ không còn trong code (`OPEN_FRIENDS`, `guest_preview`), đúng cơ chế bạn bè 2 chiều (`friendships`) và `user_posts`.
- [ ] **Đối chiếu Export & Plan History (`5.4`)**: Xác nhận engine xuất PDF là **`fpdf2`** (hỗ trợ Unicode tiếng Việt + `ExportPdfSnapshotRequest` fallback, không ghi nhầm ReportLab), xuất `.ics` múi giờ `+07:00`, và lịch sử phiên bản `v1 -> v2 -> v3`.
- [ ] **Đối chiếu Kết quả Test (`6.2`)**: Chạy và điền số liệu thật từ toàn bộ **92 file `pytest`** (`backend/tests/test_*.py`) vào bảng tổng hợp theo từng nhóm module.
- [ ] **Sơ đồ & Ảnh cần giao/duyệt**: `figures/fig-4-4-seq-auth-room-join.png`, `figures/fig-5-3-living-itinerary-versioning.png`, `figures/fig-6-6-ui-export-pdf-history.png`.

### 3.4. Nguyễn Minh Đức — Front Matter, Ch. 1, Ch. 7, UI/UX & Tổng duyệt văn phong
**File phụ trách**: `00-cover.tex`, `00-acknowledgements.tex`, `00-abstract.tex`, `00-abbreviations.tex`, `01-introduction.tex`, `02-background-related-work.tex` (`2.4`), `04-system-design.tex` (`4.5`), `06-evaluation-results.tex` (`6.5`), `07-conclusion.tex`.

- [ ] **Trang bìa & Front Matter (`00-*`)**: Điền đủ mã số sinh viên 6 thành viên, mã nhóm, họ tên & học vị GVHD, ngày nộp, kiểm tra hiển thị `usth_logo.png` rõ nét.
- [ ] **Mạch lập luận đầu–cuối (`Ch. 1` <-> `Ch. 6` <-> `Ch. 7`)**: Kiểm tra mọi mục tiêu đặt ra ở `1.3` đều có số liệu chứng minh ở Chương 6 và được trả lời đúng mức ở `7.1` (không hứa vượt kết quả).
- [ ] **Bảng Related Work (`2.4`)**: Kiểm tra so sánh công bằng, khách quan giữa TripMate AI với Google Maps/Notes, Zalo/Messenger, ChatGPT/Wanderlog và hệ thống Multi-Agent học thuật.
- [ ] **Ảnh giao diện (`6.5`)**: Chụp đủ 6 nhóm ảnh sản phẩm sắc nét, đồng nhất độ phân giải/ngôn ngữ (`fig-6-3` đến `fig-6-8`) và sơ đồ bố cục `fig-4-8-workspace-wireframe.png`.
- [ ] **Rà soát văn phong giống người (`style-sheet.md`)**: Quét toàn bài loại bỏ từ sáo AI (*delve, pivotal, seamless, showcase, tapestry, in recent years, it is worth noting that*), không dùng `---` trong văn xuôi, câu ngắn rõ nghĩa (15–20 từ trung bình), thống nhất thuật ngữ bảng `style-sheet.md`.

### 3.5. Nguyễn Tùng Dương — AI Agent, Grounding Pipeline & Case Study
**File phụ trách**: `02-background-related-work.tex` (`2.2`), `03-system-analysis.tex` (`3.1.3`), `04-system-design.tex` (`4.4`), `05-implementation.tex` (`5.3`), `06-evaluation-results.tex` (`6.3`, `6.7`), `references.bib`.

- [ ] **Đối chiếu Kiến trúc AI (`4.4`, `5.3`)**: Kiểm tra mô tả đúng Two-Phase State Machine (`MACRO_PLANNING`, `MICRO_CURATION`, `FINALIZED`), Model Abstraction Layer (DeepSeek primary + OpenAI/Gemini fallback), **5 toolkits** (`macro`, `micro`, `next_stop`, `finalized`, `chat_qa`) + `qa_tools` có quyền ghi có kiểm soát trong `worker.py` (`update_trip_facts`, `upsert_macro_proposal`, `upsert_day_theme_option`, `add_stop_candidate_option`, `insert_plan_stop`, `update_open_stop`, `adapt_finalized_stop`).
- [ ] **Đối chiếu 2 kênh AI (`5.3`, `6.7`)**: Giải thích chính xác sự khác nhau giữa Async Redis Streams Worker (`ai:tasks`, có write tools) và Direct SSE Fallback (`/api/v1/ai/chat/stream`, read-only `build_chat_qa_toolkit`) + Gateway Input Filter.
- [ ] **Đối chiếu Four-Tier Grounding (`4.4`, `6.3`)**: Xác nhận đúng 4 tầng (Pydantic schema, `GG_Place`/Google Places/OSM check, OSRM + Haversine + `+07:00` time guard + category-balanced pool, Candidate Voting).
- [ ] **Số liệu Benchmark & Case Study (`6.3`)**: Chạy `backend/tests/evaluation/grounding_benchmark.py` và điền số liệu thật; hoàn thiện 1 End-to-End Case Study (bảng chuyển trạng thái + lịch trình + ảnh bản đồ `fig-6-1-case-study-route.png`).
- [ ] **Sơ đồ & Tài liệu tham khảo**: Kiểm tra 4 hình AI đã có sẵn trong `backend/app/ai_agents/diagrams/` + `diag/Two-Stage Consensus & Grounding.png`, vẽ `figures/fig-4-7-seq-micro-curation.png`, bổ sung bài báo khoa học chuẩn IEEE vào `references.bib`.

### 3.6. Đinh Tiến Luân — Cloud Deployment, CI/CD, Performance & Security
**File phụ trách**: `02-background-related-work.tex` (`2.1`), `03-system-analysis.tex` (`3.2`), `04-system-design.tex` (`4.1`), `06-evaluation-results.tex` (`6.1`, `6.4`, `6.6`), `a-appendix.tex` (`A.1`, `A.3`).

- [ ] **Đối chiếu Hạ tầng Cloud & CI/CD (`4.1`, `6.6`)**: Kiểm tra mô tả đúng 3 workflow (`.github/workflows/ci.yml`, `cd-backend.yml`, `cd-frontend.yml`), `vercel.json`, `render.yaml`, `Dockerfile.prod`, `Dockerfile.worker`, keep-alive `/api/healthz`, OpenTelemetry (`core/telemetry.py`) và `core.agent_logs`.
- [ ] **Số liệu Load Test & SLA (`3.2`, `6.4`)**: Chạy `backend/tests/load_test/locustfile.py` đối chiếu với `sla.py`, xuất biểu đồ `figures/fig-6-2-locust-benchmark.png` và điền bảng đo p50/p95, throughput, AI Worker RAM.
- [ ] **Kiểm thử Bảo mật (`4.3`, `6.4`)**: Tổng hợp kết quả thật từ `test_auth_security_audit.py`, `test_security_injection_fixes.py`, `test_security_middlewares.py`, `test_input_sanitization_and_prompt_defense.py` và OWASP Top 10 checklist.
- [ ] **Phụ lục `A.1` & `A.3`**: Kiểm tra lệnh chạy local (Docker Compose, Alembic 2-step hoặc `upgrade head`, `PYTHONPATH` gồm `GG_Place`, BE/Worker/FE) chạy sạch trên máy mới; tổng hợp log milestone của 6 thành viên.
- [ ] **Sơ đồ & Ảnh cần giao/duyệt**: `figures/fig-4-1-cloud-architecture.png`, `figures/fig-6-2-locust-benchmark.png`, `figures/fig-6-9-cicd-pipeline.png`.

---

## 4. Cổng kiểm duyệt cuối trước khi nộp (Final Pre-Submission Gate)

Toàn nhóm thực hiện vòng soát cuối sau khi ghép đủ 7 chương:

- [ ] **Biên dịch LaTeX sạch**: `pdflatex` + `biber` (hoặc Overleaf) biên dịch 0 lỗi, không còn `??` ở `\cref` / `\cite`, không tràn lề (`Overfull \hbox`).
- [ ] **Chạy linter cấu trúc**:
  ```powershell
  D:\LT\Group_Project\backend\.venv\Scripts\python.exe C:\Users\MinhDuc\.agents\skills\report-review\scripts\lint_report.py D:\LT\Group_Project\report\main.tex
  ```
  Xác nhận **0 lỗi cấu trúc**, **0 thẻ mở `% ###iS / ###Fig / ###Tab / ###Data` còn sót**.
- [ ] **Khớp số liệu toàn văn**: Mọi con số ở `Abstract`, `Ch. 1`, `Ch. 3 (NFR)`, `Ch. 6 (Evaluation)` và `Ch. 7 (Conclusion)` khớp nhau 100%.
- [ ] **Khớp danh mục hình & bảng**: Mọi file trong `MEDIA_MANIFEST.md` đều đã tồn tại, sắc nét, caption nằm đúng vị trí (hình: dưới, bảng: trên) và đều được nhắc tới trong văn bản bằng `\cref{...}`.
- [ ] **Soát văn phong lần cuối**: Không còn câu quá dài (>30 từ), không còn từ vựng AI bị cấm trong `style-sheet.md`, đồng nhất tiếng Anh Mỹ xuyên suốt.

---

## 5. Bảng xác nhận hoàn thành (Team Sign-off)

| Thành viên | Phần phụ trách chính | Trạng thái rà soát | Trạng thái kiểm chéo | Ghi chú / Lỗi cần sửa |
|---|---|:---:|:---:|---|
| Tạ Quang Huy | DB, Core APIs, Use Case, A.2 | `[ ]` | `[ ]` | |
| Hà Đăng Huy | Tech Stack, External APIs, Map | `[ ]` | `[ ]` | |
| Phạm Đình Ánh Dương | Auth/OTP, InvitePolicy, Export, Tests | `[ ]` | `[ ]` | |
| Nguyễn Minh Đức | Front Matter, Ch.1, Ch.7, UI, Style | `[ ]` | `[ ]` | |
| Nguyễn Tùng Dương | AI Agent, Grounding, Case Study, Bib | `[ ]` | `[ ]` | |
| Đinh Tiến Luân | Cloud, CI/CD, Locust/SLA, Security, A.1 | `[ ]` | `[ ]` | |
