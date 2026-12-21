    # Group Project Report Outline — TripMate AI

> **Project Title:** _TripMate AI: Intelligent Group Activity & Travel Planning Platform_  
> **Target Format:** USTH — Department of Information and Communication Technology (ICT) Group Project Report (English, IEEE citation style `[1]`)  
> **Design Basis:** Synthesizes the full-stack Software Engineering structure of the _USTH Web Application Group Project Report_ (Requirements, RBAC Matrix, Use Cases, ERD, Sequence Diagrams, API Tables, Functionality/Load Tests, Visual Results) with the algorithmic and experimental rigor of the _AI Pipeline Report_ (Algorithms, Mathematical Formulations, Grounding Ablation Study, Quantitative Benchmarks), aligned 100% with the `TripMate_AI Agent` codebase.

---

## Front Matter

- **Cover Page**
  - University & Department: _University of Science and Technology of Hanoi — Department of Information and Communication Technology_ + USTH Logo
  - Report Type: _Group Project Report_
  - Topic: _TripMate AI: Intelligent Group Activity & Travel Planning Platform_
  - Group Number, Supervisor Name, and 6 Students (Full Name + Student ID): Ta Quang Huy, Ha Dang Huy, Pham Dinh Anh Duong, Nguyen Minh Duc, Nguyen Tung Duong, Dinh Tien Luan.
- **Abstract** _(~200–250 words, single paragraph)_
  - Problem statement (fragmented tools, preference/budget deadlocks, LLM venue hallucination in group trip planning).
  - Proposed platform (_TripMate AI_): real-time collaborative web workspace powered by a **Unified AI Agent (DeepSeek-V4)** via `AsyncOpenAI`, **Two-Phase State Execution** (Macro $\rightarrow$ Micro), **Two-Stage Consensus Flow**, and a **Four-Tier Grounding Pipeline**.
  - Cloud & engineering stack (React 18 SPA on Vercel, FastAPI + WebSocket Room Server on Render, Upstash Redis Streams/Pub-Sub/Cache, Supabase PostgreSQL 16 with Supavisor & RLS).
  - Key evaluation outcomes (Grounding accuracy, distance/budget compliance, WebSocket ACK latency, TTFT, and concurrency stability).
- **Table of Contents**
- **List of Abbreviations** _(Alphabetical: ACID, AI, API, ASGI, BAR, CCU, DAL, ERD, GPS, JWT, LLM, MSW, OSM, OTel, POI, PVR, RBAC, REST, RLS, SCCR, SPA, SVR, TTFT, UC, WS)_
- **List of Tables**
- **List of Figures**

---

## 1. Introduction _(~2–3 pages)_

- **1.1 Context and Motivation**
  - Real-world friction in coordinating group outings and vacations (2–10 friends, students, coworkers):
    1. _Tool Fragmentation:_ Switching across 5+ disconnected apps (Google Maps, TripAdvisor, Booking/Airbnb, Messenger/Zalo).
    2. _Preference & Budget Deadlocks:_ Conflicting budgets, dietary restrictions, and schedules stalling group decisions for days.
    3. _Organizer Burnout & Buried Context:_ Polls and venue links buried in chat threads; one organizer bears all itinerary edits.
  - _Figure 1:_ Comparison between traditional fragmented manual planning and TripMate AI's unified collaborative workflow.
- **1.2 Objectives**
  - **Business Objectives:** Centralize group communication, voting, and itinerary curation; reduce consensus time from days to under 15 minutes; eliminate venue hallucination and organizer overload.
  - **Technical Objectives:** Build a decoupled event-driven architecture (FastAPI + Redis Streams/Pub-Sub + Async AI Worker); enforce strict relational data integrity with SQL + `JSONB` and Row Level Security (RLS); achieve low-latency real-time sync ($< 80$\,ms WS ACK) and verifiable AI outputs ($\ge 98\%$ Place Verification Rate).
- **1.3 Organization of the Report**
  - Concise chapter-by-chapter roadmap (Chapters 1 through 7).

---

## 2. System Overview & Scope _(~3–4 pages)_

- **2.1 Practical Scope & Target Users**
  - Target group size: 2–10 participants.
  - Dual planning scopes: **Day Hangouts** (spontaneous urban outings) and **Multi-Day Vacations** (domestic Vietnam and visa-free ASEAN destinations).
  - Explicit scope boundaries: focuses on intelligent scheduling, geo-clustering, and real-time consensus; excludes visa processing and online payment gateways.
- **2.2 Feature Description**
  - **FEATURE 1: Authentication, Profile & Room Onboarding**
    - _Sub-feature 1.1:_ Email/Password Registration & Login (JWT + `httpOnly` Refresh Token rotation).
    - _Sub-feature 1.2:_ Google OAuth 2.0 Sign-In & Password Reset flow.
    - _Sub-feature 1.3:_ Collaborative Room Creation, Invite Links, Join Requests, and Friends Management.
    - _Sub-feature 1.4:_ User Profile, Avatar Customization, and Dietary/App Preferences.
  - **FEATURE 2: Two-Stage Consensus Planning Engine**
    - _Sub-feature 2.1:_ Preparation Form (`PREP_FORM`) & Desires Capture inside the Room Chat.
    - _Sub-feature 2.2:_ Stage 1 — Macro Consensus (Overall Direction & Daily Themes voting, AI Feedback/Suggestions, Host Macro Lock).
    - _Sub-feature 2.3:_ Stage 2 — Micro Curation & Candidate Stop Voting (Atomic Upvote/Veto, Host Stop Lock & Auto-Lock, 1-Click Backup Swap).
    - _Sub-feature 2.4:_ Final Plan Lock (`v1 -> v2` immutable snapshot) & Non-Destructive Plan Version History.
  - **FEATURE 3: Unified AI Agent & Grounding Intelligence**
    - _Sub-feature 3.1:_ Dual-Mode AI Interaction (`AGENT_QA` for travel/food Q&A vs. `AGENT_TRIGGER` for itinerary generation).
    - _Sub-feature 3.2:_ Four-Tier Grounding & Haversine Geo-Clustering ($\le 2.5$\,km radius, $\le 20$\,min transit).
    - _Sub-feature 3.3:_ Intelligent Budget & Two-Tier Transit Balancing (Flight vs. Land Budget).
    - _Sub-feature 3.4:_ In-Venue Dish Recommendations (`recommended_dishes`) tailored to group dietary preferences.
  - **FEATURE 4: Real-Time Collaboration & Interactive Map**
    - _Sub-feature 4.1:_ Room-Scoped WebSocket Chat & Live Consensus Synchronization.
    - _Sub-feature 4.2:_ Interactive 3-Pane Workspace (Chat + Timeline/Consensus + Leaflet Map with Google Maps deep links).
  - **FEATURE 5: Living Itinerary, Export & Trip Utilities**
    - _Sub-feature 5.1:_ On-Trip Living Itinerary Adaptation (`v2 -> v3` weather/rain or closure swap preserving history).
    - _Sub-feature 5.2:_ Itinerary Export to PDF and iCalendar (`.ics`).
    - _Sub-feature 5.3:_ Collaborative Packing Checklist (`ChecklistItem` CRUD) and Trip Memories Journal.
    - _Sub-feature 5.4:_ Bilingual Interface (`en` / `vi`) and Responsive Mobile-First UI.
- **2.3 Expected Outcomes & System KPIs**
  - Summary table of target functional deliverables, latency budgets (WS ACK $< 80$\,ms, TTFT $< 800$\,ms), AI grounding accuracy ($\ge 98\%$), and concurrency capacity (50–100 CCU).

---

## 3. Theoretical Background & Related Work _(~4–5 pages)_

- **3.1 Software Architecture & Cloud Patterns**
  - Layered Clean Architecture (Router $\rightarrow$ Service $\rightarrow$ Repository/DAL).
  - Event-Driven Asynchronous Processing with Redis Streams (`XADD`/`XREADGROUP`) and Redis Pub/Sub fan-out for horizontally scaled WebSocket Gateways.
  - Connection Multiplexing (Supavisor Transaction Mode) and Multi-Tenant Data Isolation via PostgreSQL Row Level Security (RLS).
  - Fault Tolerance using the Circuit Breaker Pattern (`PyBreaker`) and L2 Caching.
- **3.2 AI Agent & Geospatial Grounding Foundations**
  - ReAct & Native Tool-Calling paradigm with Structured Outputs (`Pydantic v2`).
  - LLM Hallucination in Travel Planning and Multi-Tier Verification.
  - Geospatial Distance Computation (Haversine formula) and Route Optimization Heuristics (Nearest-Neighbor + 2-Opt TSP refinement).
- **3.3 Technology Stack**
  - Concise rationale for each layer: React 18 + TypeScript + Vite + Tailwind CSS + Leaflet + Zustand/TanStack Query; FastAPI + Python 3.11+ AsyncIO + SQLAlchemy 2.0 Async + Alembic; `AsyncOpenAI` (DeepSeek-V4 / GPT-4o / Gemini); Supabase PostgreSQL 16 + Upstash Redis 7; Vercel + Render + GitHub Actions + OpenTelemetry.
- **3.4 Related Work & Gap Analysis**
  - **3.4.1 Landscape of Existing Solutions:** Critical review of commercial platforms (Wanderlog, Mindtrip, TripIt) and general-purpose LLM chatbots (ChatGPT, Gemini), plus academic travel-planning agent benchmarks (e.g., TravelPlanner).
  - **3.4.2 Comparative Matrix & Strategic Improvements:** _Table 1:_ Feature-by-feature comparison showing TripMate AI's unique combination of real-time group consensus, 4-tier grounding, 2.5\,km geo-clustering, budget balancing, and non-destructive living itineraries.

---

## 4. System Analysis and Design _(~8–10 pages)_

- **4.1 System Requirements**
  - **4.1.1 Functional Requirements**
    - _a. Role-Based Access Control (RBAC) Permission Matrix (Table 2):_ Granular permissions across **Host**, **Member**, and **Guest/Viewer** for Room Management, Invitations, Macro Lock, Stop Voting, Stop Lock/Swap, Final Lock, On-Trip Adaptation, Checklist, and Chat.
    - _b. Core Business Rules:_ Input Filter enforcement (`CHAT` vs. `AGENT_QA` vs. `AGENT_TRIGGER`), Two-Stage Consensus ordering (Micro curation requires Macro Lock), non-destructive versioning (`v1 -> v2 -> v3`), and room-scoped data privacy.
  - **4.1.2 Non-Functional Requirements**
    - Security (JWT + `httpOnly` cookie rotation, Bcrypt hashing, `RolesGuard`, RLS, OWASP protections), Performance & Latency budgets, Reliability & Resilience (PyBreaker 2.5\,s timeout, atomic DB upserts), Scalability (stateless FastAPI + Supavisor), and Usability/Accessibility (Flexbox/Grid responsive 375px–1440px+, WCAG AA contrast).
- **4.2 Use Case Modeling**
  - _Figure 2:_ Overall System Use Case Diagram (`diag/USECASE.png`).
  - _Figure 3:_ Role-Based Operations Diagram (Guest, Member, Host, AI Agent).
- **4.3 Use Case and Scenario Descriptions**
  - Structured specification tables (_Actor Action | System Action | Data_) with Brief Description, Actors, Pre-conditions, Basic Flow, Alternative Flows, and Post-conditions for core workflows:
    - **4.3.1 `UC_01`:** User Registration, Login & Google OAuth Authentication (_Table 3_).
    - **4.3.2 `UC_02`:** Create Room, Generate Invite Link & Approve Join Requests (_Table 4_).
    - **4.3.3 `UC_03`:** Group Chat, Prep Form Submission & AI Q&A Assistant (_Table 5_).
    - **4.3.4 `UC_04`:** Macro Roadmap Generation, Feedback Suggestion & Host Macro Lock (_Table 6_).
    - **4.3.5 `UC_05`:** Micro Curation, Candidate Stop Voting & 1-Click Backup Swap (_Table 7_).
    - **4.3.6 `UC_06`:** Final Plan Lock, Snapshot Cloning & PDF / `.ics` Export (_Table 8_).
    - **4.3.7 `UC_07`:** On-Trip Living Itinerary Adaptation (Weather / Closure Recovery) (_Table 9_).
    - **4.3.8 `UC_08`:** Collaborative Packing Checklist & Trip Memories Management (_Table 10_).

---

## 5. System Methodology and Implementation _(~16–20 pages — Technical Core)_

- **5.1 System Architecture & Cloud Deployment**
  - _Figure 4:_ High-Level 6-Layer Cloud & Component Architecture (Vercel Frontend $\leftrightarrow$ Render FastAPI Gateway $\leftrightarrow$ Upstash Redis $\leftrightarrow$ Render AI Worker $\leftrightarrow$ Supabase PostgreSQL 16 $\leftrightarrow$ External Travel/Map APIs).
  - _Table 11:_ Specification of the 6 System Interfaces (`Interfaces 1–6`).
  - _Figure 5:_ End-to-End 8-Step Asynchronous Execution Sequence (Client $\rightarrow$ Gateway $\rightarrow$ Redis Streams $\rightarrow$ AI Worker $\rightarrow$ External APIs $\rightarrow$ DAL $\rightarrow$ Redis Pub/Sub $\rightarrow$ WebSocket Broadcast).
- **5.2 Database Design**
  - **5.2.1 Relational SQL + `JSONB` Rationale & Schema Separation:** Why PostgreSQL 16 + strict AI output enforcement was chosen over NoSQL; separation of `core` and `checkpoints` schemas; `1-to-N` `Event`–`Plan` versioning; removal of redundant `expenses` table; Supavisor port 6543 configuration.
  - **5.2.2 Entity Relationship Diagram (ERD):** _Figure 6:_ Complete `core` Schema ERD (`users`, `events`, `event_members`, `invitations`, `plans`, `plan_stops`, `plan_votes`, `chat_messages`, `checklist_items`, `agent_logs`, `trip_memories`, `friendships`).
  - **5.2.3 Schema Analysis:** Concise field-level breakdown of key tables, focusing on self-referencing non-destructive links (`parent_plan_id`, `replaced_by_stop_id`), `JSONB` columns (`backup_options`, `recommended_dishes`, `metadata_`), and `checkpoints.agent_checkpoints`.
- **5.3 Unified AI Agent & Four-Tier Grounding Pipeline**
  - **5.3.1 Input Filter Layer (`filter_service.py`):** Distinguishing `CHAT`, `AGENT_QA`, and `AGENT_TRIGGER`/`PREP_FORM` to prevent unnecessary LLM calls.
  - **5.3.2 Model Abstraction Layer & Two-Phase State Machine (`model_abstraction.py`, `state_machine.py`):**
    - Lightweight `AsyncOpenAI` wrapper ($\le 512$\,MB RAM) supporting DeepSeek-V4 primary with seamless GPT-4o / Gemini fallback.
    - _Algorithm 1:_ Two-Phase Human-in-the-Loop State Machine Execution (Phase 1 Macro `tools=[]` $\rightarrow$ Human Macro Lock $\rightarrow$ Phase 2 Micro `Think–Act` loop bounded by `AI_MAX_STEPS_PER_SESSION = 15`).
  - **5.3.3 Four-Tier Grounding Pipeline:**
    - _Figure 7:_ Four-Tier Grounding Architecture.
    - _Tier 1 — Strict Schema Enforcement (`schemas.py`):_ Structured Outputs + Pydantic v2 validation for SQL compatibility.
    - _Tier 2 — Live Map & Multi-Provider Verification (`map_verifier.py`, `gmaps_adapter.py`):_ Google Places / Keyless `GGMapsWebAdapter` + OSM Nominatim, opening-hours verification, wrapped in `PyBreaker` (2.5\,s timeout) + Redis L2 Cache (24h TTL).
    - _Tier 3 — Distance Guard & Route Optimization (`geo_clustering.py`):_ Haversine formula (Eq. 1), OSRM fallback, _Table 12_ (Distance Guard parameters: $2.5$\,km radius, $\le 20$\,min transit), and _Algorithm 2_ (Nearest-Neighbor + 2-Opt Route Optimization to eliminate zigzagging).
    - _Tier 4 — Candidate Venues Multi-Choice Voting & Progressive Unlock._
  - **5.3.4 Intelligent Budget & Two-Tier Transit Balancing Engine:** `BUDGET`/`MODERATE`/`LUXURY` tiering, `Land Budget = Total Budget - Flight Budget` (`is_transit_prebooked`), _Table 13_ (Spending Allocation Matrix & Google Places `price_level` mapping), and dynamic cost trade-off heuristics.
  - **5.3.5 Typed State Persistence via Async DAL (`dal.py`):** Saving and resuming `AgentState` JSONB checkpoints in `checkpoints.agent_checkpoints`.
- **5.4 Backend Implementation & Key Sequence Diagrams**
  - **5.4.1 Authentication, JWT Rotation & RBAC Guard** (_Figure 8:_ Login & Token Refresh Sequence Diagram).
  - **5.4.2 Two-Stage Consensus, Atomic Voting & Feedback Suggestions** (`vote_service.py` PostgreSQL `ON CONFLICT DO UPDATE`, `plans.py` Macro Lock / Stop Lock / 1-Click Swap / Suggest APIs; _Figure 9:_ Consensus & Voting Sequence Diagram).
  - **5.4.3 Non-Destructive Plan Versioning & On-Trip Adaptation** (`plan_service.py`; _Algorithm 3:_ Snapshot Cloning `v1 -> v2 -> v3` & Stop Adaptation).
  - **5.4.4 Real-Time WebSocket Room Server & Redis Event Bus** (`room_socket_manager.py`, `ws.py`, `redis_events.py`; _Figure 10:_ Real-Time Chat & `plan:updated` Broadcast Sequence Diagram).
  - **5.4.5 Export Services, Checklist & AI Telemetry** (`export_service.py`, `calendar_service.py`, `checklist.py`, `metrics_logger.py` tracking `ttft_ms`, `total_duration_ms`, tokens in `core.agent_logs`).
- **5.5 Frontend Implementation**
  - **5.5.1 Core Libraries & State Architecture:** React 18, TypeScript, Vite proxy, TanStack Query, Zustand, Leaflet, MSW mock layer, i18n (`vi`/`en`).
  - **5.5.2 Key Screens & UI Components:** Landing Page, Auth Modal, Trips Dashboard, 3-Pane Collaborative Workspace (Chat + Prep Form, Macro/Micro Consensus Timeline, Interactive Leaflet Map), Packing Checklist, Trip Memories, Friends & Invitations, Profile Settings.
  - **5.5.3 Responsive UI/UX & Interactive Safeguards:** Flexbox/Grid multi-breakpoint adaptation, optimistic updates, WebSocket reconnection handling, and modal confirmations.
- **5.6 API Documentation**
  - Concise endpoint tables (_Method | Endpoint | Auth/Role | Description_) grouped by module:
    - _Table 14:_ Authentication & User Profile APIs (`/auth/*`, `/users/me`).
    - _Table 15:_ Events, Members & Invitations APIs (`/events/*`, `/invitations/*`).
    - _Table 16:_ Two-Stage Consensus, Plans & Voting APIs (`/plans/*`, `/macro-lock`, `/stops/*`, `/vote`, `/swap`, `/final-lock`, `/adapt`, `*/suggest`).
    - _Table 17:_ Real-Time Chat, WebSocket, Checklist & Export APIs (`/chat`, `/ws/rooms/{room_id}`, `/checklist`, `/export/pdf`, `/export/ics`).

---

## 6. Results and Discussion _(~7–9 pages)_

- **6.1 Functionality Testing**
  - _Table 18:_ End-to-End Functionality Test Matrix covering Auth & RBAC, Room & Invitations, Macro/Micro Consensus, Atomic Voting & 1-Click Swap, Plan Versioning (`v1 -> v2 -> v3`), Packing Checklist, Real-Time WebSocket & Redis Pub/Sub, AI Telemetry, and PDF/`.ics` Export (backed by automated `pytest` suite).
- **6.2 AI Grounding & Ablation Evaluation**
  - **Evaluation Protocol (`grounding_benchmark.py`):** Test scenarios across Day Hangouts & Multi-Day Vacations (Hanoi, Da Nang, Hoi An, HCMC, ASEAN) and 3 budget tiers.
  - **Evaluation Metrics:** Formal definitions of _Place Verification Rate (PVR)_, _Spatial Constraint Compliance Rate (SCCR)_, _Budget Adherence Rate (BAR)_, and _Schema Validity Rate (SVR)_.
  - _Table 19 (Ablation Study):_ Raw LLM Baseline vs. `+Tier 1 (Strict Schema)` vs. `+Tier 2 (Live Map Check)` vs. `Full Four-Tier Pipeline (with Haversine/2-Opt)` — reporting PVR, SCCR, BAR, SVR, and average route distance reduction (%).
  - _Table 20:_ LLM Provider & Resilience Comparison (`DeepSeek-V4` vs. fallback providers on TTFT, total latency, token cost, and PyBreaker failover behavior).
- **6.3 Performance & Concurrency Load Testing**
  - _Table 21 & Figure 11:_ Stress test results (Locust/k6 at 10, 50, and 100 CCU across 10–20 rooms): Error rate, WebSocket ACK latency ($p_{50}, p_{95} < 80$\,ms), FastAPI throughput (RPS), AI Worker memory footprint ($\le 512$\,MB), and Supavisor connection pooling stability.
- **6.4 Visual Results**
  - Annotated screenshots of the live deployed application organized by user journey (_Figures 12–19_):
    - Authentication & Trips Dashboard
    - 3-Pane Collaborative Room Workspace (Desktop & Mobile responsive views)
    - Stage 1 Macro Consensus (Overall Direction, Daily Themes, Prep Form)
    - Stage 2 Micro Curation (Candidate Voting Cards, 1-Click Swap, Dish Recommendations, Leaflet Map)
    - Finalized Plan Export (PDF / `.ics`), Packing Checklist, and Trip Memories
- **6.5 Discussion**
  - **6.5.1 Key Project Achievements:** Summarizing how architectural decisions solved the original pain points (unified workspace, 0% hallucination via 4-tier grounding, non-destructive history, resilient cloud deployment).
  - **6.5.2 Current Limitations:** Third-party map/lodging API rate limits & quotas; geographic tuning focused on Vietnam/ASEAN; benchmark evaluated on curated scenarios rather than large-scale public deployment; web-only (no native offline mobile app yet).

---

## 7. Conclusion and Future Work _(~2 pages)_

- **7.1 Conclusion**
  - Summary of the completed end-to-end platform, key engineering & AI contributions, and alignment with project objectives.
- **7.2 Future Work**
  - **7.2.1 Semantic Preference Memory & RAG (`pgvector`):** Leveraging PostgreSQL `pgvector` to personalize recommendations from past group trips and saved memories.
  - **7.2.2 Multi-Objective Dynamic Optimization & Direct Booking:** Incorporating live weather forecasts, crowd density, and affiliate booking links (hotels/flights/tours).
  - **7.2.3 Dedicated Mobile Application / Offline PWA:** Native mobile client (React Native) or offline-capable PWA with push notifications for seamless on-trip usage.

---

## Acknowledgements, References & Appendix

- **Acknowledgements:** Gratitude to the Academic Supervisor, Department of ICT (USTH), and open-source/data ecosystems (OpenStreetMap, OSRM, FastAPI, React, DeepSeek).
- **References (IEEE Style `[1]`, `[2]`, ...):** Academic papers on ReAct, Tool-Augmented LLMs, TravelPlanner / LLM Grounding, TSP 2-Opt, software architecture/real-time systems, and official documentation/commercial baselines.
- **Appendix:**
  - _Appendix A:_ Core Pydantic / JSON Schemas (`AgentState`, `MacroDraftOutput`, `PlaceStopDTO`).
  - _Appendix B:_ Deployment Configuration (`docker-compose.yml`, Render/Vercel/Supavisor architecture summary).
  - _Appendix C:_ 6-Member Team Responsibility Matrix (RACI).

---

## Estimated Page Budget & Team Ownership (~48–58 Pages)

| Chapter                                      | Core Content                                                                    | Est. Pages | Primary Owner(s)                                                                                                 |
| -------------------------------------------- | ------------------------------------------------------------------------------- | :--------: | ---------------------------------------------------------------------------------------------------------------- |
| **Front Matter**                             | Cover, Abstract, ToC, Abbreviations, Lists of Tables/Figures                    |     5      | All members (Ta Quang Huy consolidates)                                                                          |
| **1. Introduction**                          | Context, Motivation, Business & Technical Objectives, Organization              |    2–3     | Pham Dinh Anh Duong & Nguyen Minh Duc                                                                            |
| **2. System Overview & Scope**               | Scope, Feature Descriptions (F1–F5), Expected Outcomes & KPIs                   |    3–4     | Nguyen Minh Duc & Ta Quang Huy                                                                                   |
| **3. Theoretical Background & Related Work** | Architecture Patterns, AI/Grounding Theory, Tech Stack, Related Work            |    4–5     | Nguyen Tung Duong & Ta Quang Huy                                                                                 |
| **4. System Analysis & Design**              | RBAC Matrix, Business Rules, NFRs, Use Case Diagrams & 8 UC Tables              |    8–10    | Pham Dinh Anh Duong & Ha Dang Huy                                                                                |
| **5. Methodology & Implementation**          | Cloud Arch, ERD/DB, AI Agent & 4-Tier Grounding, BE/FE & API Docs               |   16–20    | Nguyen Tung Duong (5.3), Ta Quang Huy (5.2, 5.4), Ha Dang Huy & Nguyen Minh Duc (5.5, 5.6), Dinh Tien Luan (5.1) |
| **6. Results & Discussion**                  | Functionality Tests, Grounding Ablation, Load Tests, UI Screenshots, Discussion |    7–9     | Dinh Tien Luan, Nguyen Tung Duong, Ta Quang Huy, Nguyen Minh Duc                                                 |
| **7. Conclusion & Future Work**              | Conclusion & Future Directions                                                  |     2      | All members                                                                                                      |
| **Refs & Appendix**                          | IEEE References, JSON Schemas, Deployment Config, RACI                          |    4–5     | All members                                                                                                      |
