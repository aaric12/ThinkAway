# ThinkAway — Multi-Agent AI Travel Planning Platform

Think smart. Get away.

- Goal: Preserve three milestones in Git and the deployable, safe, resumable travel-planning web app specified in the PDF.
- Non-goals:
  - Real bookings/payments and social sign-in.
  - Multi-currency conversion; mobile app.
  - Streaming token UI and server-side PDF export (optional).
- Milestone 1 — Scaffold, configuration, schemas, providers (PDF §§3–8, 20):
  - [x] M1.1 Scaffold exact §4 tree; add environment.yml, requirements.txt, .gitignore, .dockerignore; pin §5.2 dependencies.
  - [x] Implement frozen typed settings, complete .env.example, Windows selector policy and configurable get_llm(); use keyless deterministic fallback.
  - [x] Implement all §6 Pydantic contracts with exact fields/defaults.
  - [x] Implement shared async geocode, flights, hotels, weather and local costs providers; validate JSON/schema outputs.
  - [x] Implement deterministic INR mocks (3 flights, 4 hotels), static style cost table, optional real flights/hotels integrations, Open-Meteo forecast and climatology fallback.
  - [x] Implement configurable 25s timeout, exponential backoff (up to two retries) for transient provider errors; test failure paths.
  - [x] Pass `pytest tests/test_providers.py`; verify all providers return valid data.
- Milestone 2 — Baseline CLI (PDF §9):
  - [x] Wrap shared providers as documented LangChain @tool functions.
  - [x] Implement six agents, domain tool subsets, schema outputs and deterministic budget math; parse/pass CLI constraints.
  - [x] Wire sequential START → flight → hotel → weather → budget → itinerary → final_response → END; no MCP/supervisor.
  - [x] Run `python -m part1_baseline.run 'Plan 3 days in Goa from Delhi, budget 35000'` on mock data; verify complete plan and schema outputs.
- Milestone 3 — Async MCP CLI (PDF §10):
  - [x] Expose five typed, documented FastMCP tools in Part 2 and final server; return JSON error dictionaries; log only stderr for stdio.
  - [x] Implement MultiServerMCPClient, stdio default and optional streamable HTTP at port 8001 /mcp; discover tools by name.
  - [x] Implement structured extraction: destination normalization, first destination, relative dates, nearest future month, default today+30 days, INR k/lakh parsing, travelers/interests/assumptions.
  - [x] Implement async fan-out flight/hotel/weather → collect → budget → itinerary → final_response; use ainvoke/astream and tool timeouts; degrade failures.
  - [x] Verify MCP-only domain calls, new-tool discovery after restart, overlapping latency in logs and valid constraints from messy Goa/25k prompt; python -m part2_mcp.run with the Part 1 query.
- Milestone 4 — Part 3 core graph (PDF §§7, 11.1–11.2, 12–13, 15):
  - [x] Implement TripState, separate agent keys, add_messages and append reducers for errors/trace.
  - [x] Implement rule + structured LLM guardrail, safe/harmful/off_topic/prompt_injection classification and blocked refusal before agents/tools.
  - [x] Implement structured supervisor extraction, selective routing, code dependency repair; clarify missing destination or required origin; trace selected agents/reason.
  - [x] Implement conditional fan-out/join, budget/itinerary skipping, refusal/clarify/final routes; use explicit route annotations/maps; generate Mermaid.
  - [x] Implement MCP domain agents (6-step limit), structured outputs, cheapest ≤1-stop flight, hotel rating within 35% budget share, code-computed prices, degraded errors.
  - [x] Implement Python budget math: travelers/days/nights, food/transport/activities, rounded 10% buffer, verdict/difference, missing components and up to four numeric savings suggestions.
  - [x] Implement Markdown itinerary with weather, hotel area, interests, spend, compact daily routes, revision feedback; combine only available sections and report assumptions/errors.
  - [x] Store §15 prompts as constants; inject today; use specified temperatures (0 or 0.4).
  - [x] Verify scenarios 1–5 routing: full Goa, weather-only Manali, hotel-only Pune, cost-only Kerala, missing destination; test blocked off-topic/injection/harmful inputs with zero domain calls.
  - [x] Test budget math, dependency repair, all routing combinations and extraction with fixed today.
- Milestone 5 — Approval and persistence (PDF §§11.3–11.4, 12):
  - [x] Implement AsyncPostgresSaver lifespan, idempotent setup, UUID4 thread_id, same-thread Command resume; configure Render DB SSL as specified.
  - [x] Implement human_review interrupt without pre-interrupt side effects; skip approval for requests without itinerary.
  - [x] Implement approve/revise loop; preserve prior draft, apply feedback, avoid refetch, increment counter only in review; fourth revision finalizes latest draft with notice.
  - [x] Verify pause/restart/resume, approve, revise, unchanged-day behavior, no refetch, revision limit and checkpoint restoration.
- Milestone 6 — API, frontend and export (PDF §§14, 16):
  - [x] Implement GET /, GET /health, POST /api/plan, POST /api/resume, GET /api/state/{thread_id}; match §14 PlanResponse schema.
  - [x] Validate query length 1–2000, UUID and action; return 422/404 as specified; enforce 120s global timeout and friendly errors.
  - [x] Implement all seven UI states: idle, loading, blocked, clarify, awaiting approval, completed, error; render constraints, assumptions, draft, budget, revision counter and final plan.
  - [x] Implement JSON fetch, button disabling, sessionStorage restoration, same-conversation clarification, retry, responsive 360px layout, accessible labels and Ctrl+Enter.
  - [x] Sanitize Markdown via DOMPurify.sanitize(marked.parse(text)); verify malicious markup cannot execute.
  - [x] Implement html2pdf.js A4 export, print CSS and ThinkAway_<destination>_<date>.pdf filename.
  - [x] Verify complete browser flow, restore draft after restart, approve/revise, validation 422 and unknown resume 404, PDF export and plan-another-trip.
- Milestone 7 — Observability, resilience, release (PDF §§17–22):
  - [x] Enable LangSmith via env, thread/agent metadata, tags and state trace lines; verify local trace callbacks, redact credentials and PII.
  - [x] Implement §18 failure matrix: LLM retry once, structured-output retry/defaults, degraded tools, startup failures, MCP health 503, duplicate-resume protection and revision-limit notice.
  - [x] Implement §19 Dockerfile and add CI container smoke test.
  - [ ] Run Docker build and startup when a daemon is available.
  - [ ] Verify traces in a configured LangSmith project.
  - [x] Configure Render PostgreSQL/web service, env vars, stdio default, /health check; verify deploy checklist and note idle cold starts.
  - [x] Document setup, run, test, deployment, env vars, API, Mermaid graph, mock mode and Design notes in README.
  - [x] Run all §21 scenarios 1–12 and unit tests in mock mode; verify weather failure Notes, no refetch, persistent resume and fourth revision finalization.
  - [x] Verify python -m pytest -q, pyflakes and node --check, `uvicorn app.main:app`, all locally executable milestone gates, complete .env.example and no committed secrets.
- Decision log:
  - 2026-12-21 — Adopt PDF v1.0 defaults and milestone order; resolve open items before affected tasks.
  - Conda Python 3.11, 19 direct pins from pip resolver. pip check clean. Add files as implemented.
  - Keyless mock uses deterministic logic. Factory smoke passed. Tracing opt-in.
  - Extracted §6 verbatim, schema smoke passed.
  - §8 validated mock counts and schemas, retry counts and errors. 5 provider tests passed. SerpAPI live calls unverified.
  - Five documented async @tool wrappers loaded.
  - Part 1 Goa CLI produced all sections via sequential graph and validated result models. 5 regression tests passed.
  - python -m part2_mcp.run with baseline query matches Part 1 byte for byte. Live stdio discovery and three-way concurrency barrier passed. 7 tests passed.
  - 17 tests passed including scenarios 1–8, 32 routing masks, budget and Mermaid. Core without saver finalizes directly for isolated tests.
  - Local PostgreSQL lifespan restart, approve, revise, trace preservation, day preservation and limit passed.
  - FastAPI TestClient passed 422, 404, health, plan, restore and approve. Revision count and interrupt ID in HTTP headers preserve §14 body.
- [x] Audit PDF and initial tree. Git root checkpoint preserves M1–5, CLIs and partial M6. pip check clean, python -m pytest -q 20 passed, both CLI output hashes identical on baseline query. AGENTS.md updated for single application.
- [x] Consolidation from 3baf52c. Moved MCP client to app, normalization to common/parse.py, agents to app/nodes, direct wrappers to tests. Migrated pytest suite 20 passed before and after removing both reference trees. pyflakes clean.
- [x] M6 app/templates, static JS and tests/browser.cjs. node --check clean, pytest 20 passed. Chrome 360px seven states, Ctrl+Enter, sanitize, restart, revise, approve, PDF (246870 bytes), reset and retry passed.
- [x] M7 app/main.py, common, nodes, tests/test_resilience.py. pytest 30 passed, pyflakes and JS syntax clean. Tested redaction, callbacks, missing MCP and DB, degraded weather, duplicate versions, failed approval recovery. Hosted traces unavailable without key. Keep MCP 1.x because adapter excludes 2.x.
- [x] Dockerfile, ignore files, render.yaml and .github/workflows/ci.yml. YAML parsed, Render JSON schema validation passed. Docker unavailable. Streamable HTTP smoke discovered 5 tools and invoked local costs after switching to stateless JSON. pytest 32 passed. Chrome verified A4 and scenario 1 export.
- [x] Final audit of all 21 PDF pages, README, common/parse.py, agent suggestions, demo banner and test isolation. All 12 scenarios covered in mock mode. python -m pytest -q 34 passed. node tests/browser.cjs passed including forced network failure, two downloads and process restart. pyflakes, compileall, node --check, pip check, git diff --check, settings and Mermaid parity passed. uvicorn app.main:app and GET /health 200. Git credential-pattern scan clean. No remote publishing or deployment.

## Independent release audit · 2026-12-21

- [x] Re-extracted all 21 specification pages and reviewed AGENTS.md, contracts, production code, tests, CI, Dockerfile and Blueprint. One ASGI entry point. Historical CLIs remain in Git. No duplicate application or removable direct runtime pin identified. MCP requires python-multipart. pytest and pytest-asyncio are test dependencies included by the specification.
- [x] Baseline python -m pytest -q passed 34. Three new regression cases failed initially. Fixed grouped exclusions, selective weather queries, one-way fares, unknown country assumptions and unrelated coding feedback in app/nodes and common/parse.py. Validated INR and plausible weather ranges. Prevented stdio child from reloading parent secrets in app/mcp_client.py. Added tests in test_graph_flow, test_guardrail and test_mcp. Made tests/browser.cjs explicitly use the keyless stdio configuration.
- [x] Fresh PostgreSQL 18.7 peer-authenticated local cluster. Verified initdb, createdb, pg_ctl restart and saved checkpoint rows. README includes the alternate setup. Uvicorn /health 200. Final python -m pytest -q passed 38 in 6.61s. All twelve mock scenarios covered, including restart, duplicate review, fourth revision and degraded weather. Stdio discovery after server restart accepted an added probe. Separate streamable HTTP smoke discovered five tools and completed a full plan. Live Open-Meteo forecast and historical queries succeeded.
- [x] node tests/browser.cjs passed in Chrome at 360 px with process restart, malicious markup, revision, approval, A4 download (272500 bytes), four-day Goa PDF, reset and deliberate network abort with retry. pyflakes, Black check (33 files), compileall, node --check for both scripts, pip check and git diff --check clean.
- [x] pip-audit of 80 installed package versions including all 19 pins found no known vulnerabilities. No matches in Git history for checked key patterns or configured secret values. Settings keys match .env.example. Render JSON schema validation and CI YAML parsing passed. No push or deployment.
- [ ] External gates remain open. Docker CLI absent. Hosted LangSmith, live model and SerpAPI calls, GitHub Actions and Render runtime unverified. Before public exposure restrict access, rate-limit, set spending limits and checkpoint retention, protect bearer UUIDs in logs, and retain single-worker coordination.

## ThinkAway rebrand

- [x] Checkpoint a0f566a preserves the audited application before branding changes. Updated app/templates, static CSS and JS, FastAPI metadata, export metadata and filenames, tracing defaults, MCP display name, Docker, Render, CI, environment.yml, .env.example, README, AGENTS and tests.
- [x] python -m pytest -q passed 38 tests. Chrome browser flow passed with two Uvicorn starts, health, 360px wordmark colors, tagline, title, restore, approval and A4 download. Verified OpenAPI, Swagger and ReDoc in TestClient. Rendered the 276850-byte PDF and verified the visible wordmark, tagline, metadata and ThinkAway filename. Pyflakes, node --check, git diff --check, CI YAML parsing and Render schema validation passed.
- [x] Legacy search reviewed. Retain tripmate and tripmate_test databases, tripmate-db on Render, tripmate MCP alias, existing Conda environment, existing .env overrides and original TripMate_AI_Build_Specification.pdf. No checkpoint or tool contract changes. No remote configured, push or deployment.


## Authorized consumer workspace migration
- [x] 1. Audit and migration plan. PDF rechecked, reviewed repository, API and database. Baseline python -m pytest -q passed 38. Checkpoint 4b8392b. AGENTS.md now authorizes React, accounts and user-owned trips. Preserve unowned legacy data privately.
- [x] 2. React setup and reusable design system
- [x] 3. Landing page and public navigation
- [x] 4. Planner migration and results visualization
- [x] 5. Authentication and session security
- [x] 6. Dashboard and trip persistence
- [x] 7. Responsive design and accessibility
- [x] 8. Production build and deployment configuration
- [x] 9. Independent integration and security audit
- 2 · frontend package lock, Vite, base.css, shared components, API service and utilities. npm run lint clean, npm test 3 passed. Use Node 22.12+ or 24.
- 3 · Home.jsx, main.jsx and public.css built and linted after adjusting Inter import. Browser navigation to be tested with accounts.
- 4 · Planner.jsx, Results.jsx and planner.css compiled. Server verdict chart, versioned reviews and lazy PDF export. Three utility tests and ESLint passed. Integration checks deferred until authenticated API.
- 5 · app/accounts.py, db.py, migration 001, Account.jsx, config and tests. Argon2id, 7-day HttpOnly opaque sessions, non-simple custom header and PostgreSQL throttling. pytest 40 passed. React build and lint passed.
- 6 · Migration 002 and trips.py implement summary rows tied to original thread UUIDs with owner checks. Main response extended with structured fields. Trips.jsx and Workspace.jsx use actual rows. 41 pytest passed including cross-user denial and delete, frontend build and lint passed.
- 7 · Chrome at 1440, 1180, 820 and 360. Fixed stale redirect after registration, avatar, chart resizing and mobile jump links. Reviewed real downloaded A4 PDF and approval after restart. React browser suite passed, pytest 41, frontend 3 and ESLint passed before retiring legacy UI.
- 8 · Node 24 clean install and Vite production build passed. Chrome via port 5173 proxy registered a user, checked dashboard and produced hotel results. FastAPI routes, Dockerfile, Render secure cookies, CI and ignore files updated. Render schema and workflow YAML parsed. Docker unavailable.
- 9 · Reviewed app/accounts.py, main.py, trips.py, migrations, tests, frontend proxy and deployment. Corrected origin handling, verified HTTPS cookie flags and updated README and scripts/local-db.sh. python -m pytest -q passed 42 with PostgreSQL, npm test passed 3, node frontend/tests/browser.cjs passed including restart, revision, PDF and deletion. Black, Pyflakes, compileall, pip check, ESLint and git diff --cached --check clean. npm audit and pip-audit reported zero known vulnerabilities. Vite production build passed with large lazy planner and export chunks. Single worker required. Deletion retains inaccessible checkpoints.
- Next action: Verify Docker build and startup on a Docker host. CI, Render and live providers remain unverified. Obtain authorization before publishing or deploying. Review checkpoint retention and abuse controls before public release.
