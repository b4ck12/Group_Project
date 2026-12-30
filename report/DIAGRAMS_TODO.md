# Danh sach Diagram can ve & chen vao Report — TripMate AI

File theo doi tap trung toan bo so do, bieu do, va hinh anh cho bao cao LaTeX (`report/main.tex`).
Tat ca file hinh sau khi ve/chup xong dat vao thu muc `report/figures/` theo dung cot **Ten file dich**.

---

## 1. Can ve moi — 11 so do ky thuat bat buoc (da co placeholder trong report)

| Status | # | Chuong / File:Dong | LaTeX Label | Ten file dich (`report/figures/`) | Loai so do | Noi dung bat buoc can ve |
|---|---|---|---|---|---|---|
| [ ] | 1 | Ch. 1 (`1.1`) — `chapters/01-introduction.tex:13` | `fig:problem-vs-tripmate` | `fig-1-1-problem-vs-tripmate.png` | Comparison | Trai: lap lich thu cong phan manh (Zalo/Messenger, Google Maps, TripAdvisor, Notes) -> deadlock. Phai: phong cong tac hop nhat TripMate AI (Chat + Two-Stage Consensus + Leaflet Map). |
| [ ] | 2 | Ch. 1 (`1.5`) — `chapters/01-introduction.tex:46` | `fig:contract-first-workflow` | `fig-1-2-contract-first-workflow.png` | Workflow | Sprint 0 Contract Session (OpenAPI + DB Schema + MSW + AI Fixtures) -> tach 6 track song song (BE-Core, BE-Services, BE-Platform/FE-Core, FE-Growth, AI Agent, Security/DevOps) -> merge qua GitHub Actions CI. |
| [ ] | 3 | Ch. 2 (`2.3`) — `chapters/02-background-related-work.tex:34` | `fig:tech-stack-layers` | `fig-2-2-tech-stack-layers.png` | Layered Stack + Logo | 5 tang kem logo: Presentation (React 19, Vite 8, Tailwind, Leaflet), Gateway & Worker (FastAPI, SQLAlchemy Async, OpenAI SDK, DeepSeek, PyBreaker, fpdf2), Data & Queue (Supabase PostgreSQL, Upstash Redis), External APIs (`GG_Place`, OSM, OSRM, Weather), Deployment (Vercel, Render, GitHub Actions). |
| [ ] | 4 | Ch. 3 (`3.4`) — `chapters/03-system-analysis.tex:80` | `fig:activity-consensus` | `fig-3-2-activity-consensus.png` | UML Activity (Swimlanes) | 3 lan (`Members`, `Host`, `AI Agent`): Prep Form & Readiness -> Stage 1 Macro Proposals -> Macro Lock -> Stage 2 Grounded Micro Curation -> Candidate Voting & 1-Click Swap -> Final Lock -> On-Trip Living Itinerary Adaptation. |
| [ ] | 5 | Ch. 4 (`4.1`) — `chapters/04-system-design.tex:17` | `fig:cloud-architecture` | `fig-4-1-cloud-architecture.png` | Deployment Architecture | Browser (Vercel SPA) -> HTTPS/WSS -> Render Backend Gateway (FastAPI) <-> Upstash Redis (Streams + Pub/Sub + Cache) <-> Render AI Worker -> Supabase PostgreSQL (Supavisor 6543 / Direct 5432) + External APIs (DeepSeek/OpenAI/Gemini, `GG_Place`/Google Places/OSM, OSRM, OpenWeather, ExchangeRate, Flights). |
| [ ] | 6 | Ch. 4 (`4.2`) — `chapters/04-system-design.tex:30` | `fig:erd` | `fig-4-2-erd.png` | ERD (17 bang) | 2 schema: `core` (16 bang: `users`, `user_posts`, `friendships`, `events`, `event_members`, `invitations`, `event_join_requests`, `room_live_states`, `chat_messages`, `plans`, `plan_stops`, `plan_votes`, `checklist_items`, `trip_memories`, `memory_comments`, `agent_logs`) va `checkpoints` (1 bang: `agent_checkpoints`), du PK/FK, `1:N`, `N:M`, self-FK (`parent_plan_id`, `replaced_by_stop_id`). |
| [ ] | 7 | Ch. 4 (`4.3`) — `chapters/04-system-design.tex:166` | `fig:seq-auth-room-join` | `fig-4-4-seq-auth-room-join.png` | UML Sequence | Guest -> Auth (Email/OTP hoac Google/Facebook OAuth2) -> JWT + Refresh Cookie -> `POST /events/join-by-code` -> check `InvitePolicy` (`INSTANT` / `FRIENDS_AUTO` / `APPROVAL_REQUIRED`) -> them `EventMember` hoac tao `EventJoinRequest` + ban User WS cho Host -> Host Approve/Reject -> cap nhat UI. |
| [ ] | 8 | Ch. 4 (`4.4`) — `chapters/04-system-design.tex:265` | `fig:seq-micro-curation` | `fig-4-7-seq-micro-curation.png` | UML Sequence | AI Worker -> `micro_curator` -> Tier 1 Pydantic Schema -> Tier 2 `MapVerifierService` (`GG_Place` -> Google Places -> OSM Nominatim) -> Tier 3 `geo_clustering` + OSRM Matrix (+07:00 time/category guard) -> luu `PlanStop` (`candidate_options` + `backup_options`) -> Redis Pub/Sub -> `TimelinePanel` & `MapPanel`. |
| [ ] | 9 | Ch. 4 (`4.5`) — `chapters/04-system-design.tex:271` | `fig:workspace-wireframe` | `fig-4-8-workspace-wireframe.png` | Wireframe | Desktop 3-Pane Workspace (Trai: `ChatPanel` + `@TripMate` & avatars; Giua: `PrepStageView`/`TimelinePanel` + Day tabs, voting cards & Lock Schedule; Phai: `MapPanel` + Leaflet pins & Map/Satellite; Tren: icon-only Navbar) ben canh Mobile 3-Tab responsive. |
| [ ] | 10 | Ch. 5 (`5.1`) — `chapters/05-implementation.tex:17` | `fig:module-dependency` | `fig-5-1-module-dependency.png` | Component / Dependency | Backend Clean Architecture (`api/v1` -> `services` -> `ai_agents` -> `models`/`schemas` -> `core`) + adapters (`GG_Place`, `hotel_api`, `plane_ticket`); Frontend Feature-Sliced (`features/*` -> `components` -> `lib/apiClient` & `wsClient` -> `store/useAppStore`). |
| [ ] | 11 | Ch. 5 (`5.4`) — `chapters/05-implementation.tex:41` | `fig:living-itinerary-versioning` | `fig-5-3-living-itinerary-versioning.png` | State / Versioning | `Plan v1` (Macro Locked, `macro_roadmap` JSON) -> `parent_plan_id` -> `Plan v2` (Finalized Locked, `PlanStops`) -> `parent_plan_id` -> `Plan v3` (On-Trip Adapted khi mua, stop cu noi sang indoor backup qua `replaced_by_stop_id`). |

---

## 2. Can xuat / chup tu cong cu ngoai — 2 hinh (da co placeholder trong Ch. 6)

| Status | # | Chuong / File:Dong | LaTeX Label | Ten file dich (`report/figures/`) | Cach lay |
|---|---|---|---|---|---|
| [ ] | 12 | Ch. 6 (`6.4`) — `chapters/06-evaluation-results.tex:96` | `fig:locust-benchmark` | `fig-6-2-locust-benchmark.png` | Xuat bieu do p50/p95 latency (ms) va throughput (req/s) tu lan chay Locust (`backend/tests/load_test/locustfile.py`, 50--100 CCU, 10--20 phong) doi chieu nguong `sla.py`. |
| [ ] | 13 | Ch. 6 (`6.6`) — `chapters/06-evaluation-results.tex:187` | `fig:cicd-pipeline` | `fig-6-9-cicd-pipeline.png` | Chup man hinh GitHub Actions xanh (`ci.yml`, `cd-backend.yml`, `cd-frontend.yml`) va trang thai deploy Vercel / Render, hoac ve so do pipeline CI/CD. |

---

## 3. Da co san anh goc trong repo — 6 placeholder chi can copy & chen vao

| Status | Chuong / File:Dong | LaTeX Label | Ten file dich (`report/figures/`) | Nguon co san trong repo / git | Ghi chu |
|---|---|---|---|---|---|
| [ ] | Ch. 2 (`2.2`) — `chapters/02-background-related-work.tex:17` | `fig:react-to-toolcalling` | `fig-2-1-react-to-toolcalling.png` | `backend/app/ai_agents/diagrams/Evolutionfromtext-basedReActtotool-callingReAct.png` | Co them `openio_toolcalling.png` cung thu muc neu muon tach rieng thanh 2 hinh. |
| [ ] | Ch. 3 (`3.3`) — `chapters/03-system-analysis.tex:53` | `fig:usecase-overall` | `fig-3-1-usecase-overall.png` | `docs/diag/TripMate_AI_UseCase_bg.png` *(moi nhat, co `.svg`/`.mdj`)* hoac `diag/USECASE.png` (git HEAD) | Nen dung ban moi trong `docs/diag/`. |
| [ ] | Ch. 4 (`4.3`) — `chapters/04-system-design.tex:164` | `fig:seq-realtime-chat` | `fig-4-3-seq-realtime-chat.png` | `diag/REALTIME CHAT.png` *(trong git HEAD `921f8c1`)* | Chay `git checkout -- diag/` de lay lai file ra disk. |
| [ ] | Ch. 4 (`4.4`) — `chapters/04-system-design.tex:211` | `fig:consensus-grounding` | `fig-4-5-consensus-grounding.png` | `diag/Two-Stage Consensus & Grounding.png` *(trong git HEAD `921f8c1`)* | Chay `git checkout -- diag/` de lay lai file ra disk. |
| [ ] | Ch. 4 (`4.4`) — `chapters/04-system-design.tex:213` | `fig:agent-context-design` | `fig-4-6-agent-context-design.png` | `backend/app/ai_agents/diagrams/THEEXECUTIONCONTEXT-CENTEREDDESIGN.png` | Copy truc tiep sang `report/figures/`. |
| [ ] | Ch. 5 (`5.3`) — `chapters/05-implementation.tex:31` | `fig:agent-five-methods` | `fig-5-2-agent-five-methods.png` | `backend/app/ai_agents/diagrams/FiveCoreMethodAgentImplementation.png` | Copy truc tiep sang `report/figures/`. |

---

## 4. Tuy chon bo sung — chua chen placeholder trong report

Co the ve/chup them neu muon bao cao day hon (nhu cac bao cao mau trong `ref/`):

| Status | Ten goi y | Vi tri de xuat | Loai | Noi dung |
|---|---|---|---|---|
| [ ] | `tripmate-logo.png` | Trang bia (`chapters/00-cover.tex`) | Logo | Export tu `frontend/public/favicon.svg`, dat duoi tieu de neu muon. |
| [ ] | `fig-2-x-openai-toolcalling.png` | Ch. 2 (`2.2`) | Diagram (co san) | Dung file co san `backend/app/ai_agents/diagrams/openio_toolcalling.png` de tach rieng vong lap tool-calling khoi `fig-2-1`. |
| [ ] | `fig-4-x-seq-voting-lock.png` | Ch. 4 (`4.3` / `4.4`) | UML Sequence | Luong Candidate Voting -> Stop Lock -> Progressive Unlock -> 1-Click Backup Swap qua Room WS. |
| [ ] | `fig-4-x-seq-living-itinerary.png` | Ch. 4 (`4.4`) / Ch. 5 (`5.4`) | UML Sequence | Thoi tiet xau -> `adaptive_replanner` nhan ban `v2 -> v3`, thay stop outdoor bang indoor backup. |
| [ ] | `fig-5-x-seq-pdf-export.png` | Ch. 5 (`5.4`) | UML Sequence | Xuat PDF tieng Viet (`fpdf2` + `ExportPdfSnapshotRequest` fallback) va file `.ics`. |
| [ ] | `fig-5-x-seq-notifications.png` | Ch. 4 (`4.3`) / Ch. 5 | UML Sequence | `notification_service.py` gui thong bao real-time qua User WS va email SMTP. |
| [ ] | `fig-5-x-seq-friends-memories.png` | Ch. 5 | UML Sequence | Ket ban 2 chieu (`friendships`) va upload anh/dang bai Trip Memories (`POST /uploads/image`). |
| [ ] | `fig-6-x-ui-auth-otp.png` | Ch. 6 (`6.5`) | Screenshot UI | Man hinh `AuthModal` (Email/OTP 6 so + Google/Facebook OAuth2). |

---

## 5. Da co san va da chen trong report — 13 hinh (khong can lam lai)

- Logo bia: `report/usth_logo.png`
- Ban do Case Study Da Nang: `report/figures/fig-6-1-case-study-route.png`
- Landing Page song ngu: `report/figures/fig-6-3-ui-landing-auth.png`
- Workspace Macro (Stage 1): `report/figures/fig-6-4-ui-workspace-macro.png`
- Workspace Micro (Stage 2): `report/figures/fig-6-5-ui-workspace-micro.png`
- Plan History Modal: `report/figures/fig-6-6-ui-export-pdf-history.png`
- Trip Memories Blog: `report/figures/fig-6-7-ui-social-memories.png`
- Room Management Modal (Host): `report/figures/fig-6-8-ui-admin-telemetry.png`
- Friends & Social Graph: `report/figures/fig-6-9-ui-friends-social.png`
- Shared Packing Checklist: `report/figures/fig-6-10-ui-checklist.png`
- Trips Dashboard: `report/figures/fig-6-11-ui-trips-list.png`
- Profile Settings: `report/figures/fig-6-12-ui-profile-settings.png`
- System Admin Console: `report/figures/fig-6-13-ui-system-admin.png`

---

## 6. Cach thay placeholder bang anh that trong LaTeX

Thay dong:
```latex
\diagramplaceholder{fig:ten-label}{figures/ten-file.png}{...}{Caption cua hinh.}
```
bang:
```latex
\begin{figure}[H]
\centering
\includegraphics[width=0.95\textwidth]{ten-file.png}
\caption{Caption cua hinh.}
\label{fig:ten-label}
\end{figure}
```
*(Khong dung `\path{...}` ben trong `\caption{...}`; neu ten file co `_` thi dung `\texttt{ten\_file}`.)*

## 7. Dong bo ten file nho can luu y
- `report/MEDIA_MANIFEST.md` dang ghi `fig-2-3-tech-stack-layers.png`, con `chapters/02-background-related-work.tex:34` dang dung `fig-2-2-tech-stack-layers.png` — dat ten file theo `chapters/02-background-related-work.tex` (`fig-2-2-tech-stack-layers.png`) de thay thang vao placeholder.
- `report/figures/fig-6-9-ui-friends-social.png` va placeholder `figures/fig-6-9-cicd-pipeline.png` cung mang so `6-9` nhung khac ten file nen khong bi ghi de.
