# Style Sheet & Human-Like Academic Writing Guide — TripMate AI Report

Living style guide for all 6 authors. Every chapter drafted later must follow these rules before review.

## 1. Governing Venue Rules (USTH ICT Group Project)
- **Institution**: University of Science and Technology of Hanoi (USTH), Department of Information and Communication Technology (ICT).
- **Document type**: Group Project Report (English, LaTeX, compiled to PDF).
- **Reference models**: USTH GP2526 Group 30 (Web App structure), USTH ICT Group 49 (LaTeX formatting), USTH Bachelor Thesis on Multi-Agent Tourism Planning (AI evaluation & case study rigor).
- **Language**: American English, consistent throughout.
- **Citation style**: IEEE numeric (`[1]`, `[2]`), ordered by first appearance.
- **Numbering**: ISO 2145 via LaTeX automatic numbering (`1`, `1.1`, `1.1.1`; max 3 numbered levels; no trailing dots; no hand-typed numbers in headings).

## 2. Human-Like Prose Rules (from `academic-humanizer`, `academic-writing-style`, `humanizer`)
1. **Plain, direct sentences**: Average 15–20 words per sentence; split sentences over 25–30 words or with 3+ subordinate clauses. Mix short (6–10 words), medium (15–20 words), and occasional longer sentences for natural rhythm.
2. **Evidence-bound verbs**: Use *shows*, *indicates*, *measures*, *reduces* with exact figures/tables. Avoid over-claiming verbs (*proves*, *guarantees*, *revolutionizes*, *significantly outperforms* without a test/number).
3. **Banned AI vocabulary & filler**: Do not use *delve*, *underscore*, *intricate*, *tapestry*, *testament*, *pivotal*, *showcase*, *foster*, *seamless*, *landscape* (abstract), *paramount importance*, *paves the way*, *in recent years*, *it is worth noting that*, *not just X, but Y*.
4. **No em-dashes (`---`) in prose**: Recast with commas, parentheses, colons, or separate sentences. Use en-dashes (`--`) only for numeric ranges (`2--10`, `20--25`).
5. **No mechanical transition chains**: Never open consecutive sentences/paragraphs with *Moreover*, *Furthermore*, *Additionally*, *Firstly/Secondly/Finally*. Let topic continuity carry flow.
6. **Prose over bullet bloat**: Present explanations in cohesive paragraphs; use lists or tables only for genuine enumerations, requirements, or comparisons.
7. **Voice & tense**: Neutral third-person or restrained first-person plural (*we* for design choices and experiments). Present tense for system facts and report structure; past tense for completed implementation and test runs.
8. **Claim-evidence discipline**: Every quantitative claim points to a table, figure, metric, or citation. Never alter or invent numbers.

## 3. Terminology (One Name Per Concept)
| Use | Do not use | Notes |
|---|---|---|
| TripMate AI | TripMate, the app, the tool | Official platform name |
| Two-Stage Consensus | 2-step flow, dual lock | Macro Consensus -> Micro Curation |
| Macro Consensus | Phase 1 draft, roadmap stage | Stage 1 (Macro Lock) |
| Micro Curation | Phase 2, stop picking | Stage 2 (Candidate voting & Final Lock) |
| Four-Tier Grounding Pipeline | 4-layer check, anti-hallucination stack | Schema, Map/Web Check, Distance/OSRM Guard, Candidate Voting |
| Living Itinerary | dynamic schedule, live replan | Non-destructive `v2 -> v3` adaptation |
| Backend Gateway | API server, FastAPI backend | FastAPI REST + WebSocket service |
| AI Worker | background job, agent runner | AsyncIO Redis Streams worker |
| Host | room admin, owner, leader | Room-level `HOST` role |
| System Admin | superadmin, web admin | Platform-level `ADMIN` role |

## 4. Abbreviations
Define on first use in running text and register in `main.tex` / Abbreviations table:
`AI`, `API`, `ASGI`, `CI/CD`, `CRUD`, `DAL`, `DTO`, `ERD`, `GPS`, `HTTP`, `ICT`, `JSON`, `JWT`, `LLM`, `OAuth2`, `ORM`, `OSM`, `OSRM`, `POI`, `RBAC`, `REST`, `RLS`, `SPA`, `SSE`, `UI/UX`, `WS`.

## 5. Figures, Tables, and Units
- **Captions**: Figure captions below; table captions above. Captions state what is shown and under what condition.
- **Cross-references**: Use `\cref{fig:...}`, `\cref{tab:...}`, `\cref{sec:...}` consistently.
- **Units**: Use `siunitx` (`\SI{2.5}{\kilo\meter}`, `\SI{200}{\milli\second}`, `\SI{512}{\mega\byte}`).
- **Skeleton markers**: `% CONTENT:` describes what the section must deliver; `% ###iS` = open text/lead-in; `% ###Fig` = figure to insert; `% ###Tab` = table to insert; `% ###Data` = measured result to fill.
