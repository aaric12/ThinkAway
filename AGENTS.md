- Objective: Build ThinkAway, the Multi-Agent AI Travel Planning Platform with MCP, resumable human approval, PDF export, and Docker/Render deployment.
- Brand: ThinkAway (thinkaway). Tagline “Think smart. Get away.” Use navy #172B4D, ocean #203D66, sky #4B91E8, light sky #78B8FF, powder #DCE9FA and ice #EAF1FA. Think is navy/white, Away sky/light sky. Inter and Lucide. No decorative art or fabricated progress. Preserve historical PDF, database names, MCP alias, tool contracts and checkpoint identifiers.
- Scope guardrail: Follow PLANS.md in order and continue automatically. Keep one web app. Reference CLIs live in the initial Git checkpoint only.
- Stack & key paths:
  - Use Python 3.11 (Conda thinkaway, existing tripmate environments supported), LangGraph, LangChain, Pydantic, FastMCP, langchain-mcp-adapters, httpx, tenacity.
  - Use FastAPI/uvicorn, PostgreSQL/AsyncPostgresSaver, psycopg, LangSmith, Docker/Render.
  - Use frontend/ with React JS, Vite, React Router, plain CSS, Recharts, marked, DOMPurify and html2pdf.js. Serve dist via FastAPI.
  - Keep config, LLM factory, schemas and providers in common/; keep prompts in app/prompts.py.
  - Use app.main:app, app/mcp_client.py and mcp_server/server.py.
  - Preserve app/main.py, app/state.py, app/graph.py, app/nodes/, frontend/src/, tests/.
  - Protect .env, secrets, __pycache__/, .venv/, generated *.pdf and build outputs; never commit credentials or generated outputs; maintain .env.example.
- Verification commands:
  - Setup: `conda create -n thinkaway python=3.11 -y`; `conda activate thinkaway`; `pip install -r requirements.txt`.
  - Environment: `cp .env.example .env` only if .env does not exist; fill secrets externally.
  - Provider tests: `pytest tests/test_providers.py`.
  - Run python -m pytest -q, pyflakes app common mcp_server tests and npm --prefix frontend run build, npm --prefix frontend run lint and npm --prefix frontend test. See README for Docker.
  - Verify migrated milestones with tests/test_graph_flow.py and tests/test_mcp.py.
  - App: `uvicorn app.main:app`; verify GET /health.
  - Run applicable checks after every edit; cross-check results against PDF contracts and milestone acceptance; never mark done or finish with failing checks.
- Hard constraints:
  - Read TripMate_AI_Build_Specification.pdf in full; follow Section 20 order and every acceptance criterion; implement complete runnable files, not stubs.
  - Pin latest stable dependencies at build time; adapt illustrative snippets to installed APIs; ask before unapproved dependencies or schema changes.
  - Load secrets from environment; never hard-code keys, leak exceptions/PII, or log credentials.
  - Model selection lives in common/config.py and common/llm.py. OpenAI defaults to gpt-4o-mini. Groq uses langchain-groq and openai/gpt-oss-20b with server-only GROQ_API_KEY. MODEL_NAME overrides either default. LLM_PROVIDER=demo or default OpenAI without a key selects keyless reasoning independently of USE_MOCK_DATA.
  - Keep JSON Schema and tool requests separate. Validate structured results and tool names, preserve trusted MCP arguments and Python budget math. Never fall back to demo after a live model failure. Keep credentials and account data out of model inputs. Use tests/test_groq.py offline and python -m scripts.verify_groq only with an authorized key and simulated travel data.
  - From Part 2 onward use async throughout; use httpx.AsyncClient and asyncio.sleep; never block the event loop.
  - Use shared providers; discover MCP tools by name; never write stdout in stdio MCP server; log to stderr.
  - Preserve Pydantic contracts; validate tool results; compute prices, totals and dependency repair in Python; never invent bookings, flights or prices.
  - Use guardrails before agents/tools; sanitize rendered Markdown with DOMPurify; enforce UUID/thread validation, timeouts, retries, revision limit and durable checkpoints.
  - Exclude real bookings/payments, currency conversion and mobile app; streaming UI and server PDF export are optional.
- State loop:
  - Read PLANS.md before coding or resuming after a model switch; review relevant PDF sections and existing files.
  - Complete one task at a time; inspect the diff, rerun checks, and independently compare output to acceptance criteria.
  - Immediately check off verified tasks, log key decisions/deviations and test results, and advance Next Action; leave blocked tasks unchecked.
  - Stop before unresolved critical decisions; ask for input; keep each milestone runnable; record deviations in README Design notes.

## Approved workspace extension
The user authorizes the React migration, eight pages, accounts, dashboard, settings and owned trip lifecycle over the original PDF. Use additive versioned SQL migrations. Never reset checkpoints or assign anonymous threads to accounts. Require ownership on all trip operations. Use Argon2id, opaque expiring HttpOnly sessions, CSRF checks and login throttling. Keep one worker, same-origin browser API, keyless mocks, agent routing, approval, revision policy and A4 export. Verify desktop through mobile with Chrome. Do not publish or deploy.

## Live travel data
Keep USE_MOCK_DATA independent from Groq and OpenAI. Live SerpApi failures must never return demo quotes. Keep SERPAPI_KEY server-only and out of URLs in logs. Preserve the five MCP signatures. Run tests/test_live_providers.py offline. Live requests consume quota, so use synthetic inputs and avoid unnecessary repeats. Treat flight prices as party totals. Prefer tax-inclusive hotel stay quotes, mark uncertain fees and incomplete estimates, retain retrieval times in saved plans and exports. Distinguish Open-Meteo forecasts, historical estimates and simulated weather. Keep Open-Meteo and GeoNames attribution. Preserve per-user limits, process-level quotas, cache coalescing and no searches on revisions. Never add booking or payment actions.

## Neon PostgreSQL
- Keep .env local and .env.neon private (0600). Select THINKAWAY_DB=neon or neon-pooled in the launch shell only. Never source local-db.sh in that shell. Never print DSNs or rerun init over .env without a private backup.
- Production uses PostgreSQL only. Preserve Argon2id, psycopg transactions, LangGraph autocommit and verified TLS. Apply only additive migrations. No local data imports or destructive operations.
- Use a separate local database and fresh shell for pytest and browser tests. Never target the production branch with regression fixtures.

## LangSmith
- Preserve the explicit privacy boundary in common/observability.py. Keep implicit LangChain tracing off. Export only generated run IDs, fixed operation names, allowlisted routing labels, timing, counts and safe outcome flags. Never serialize graph state, raw errors, model content, account identifiers, credentials, tool arguments or feedback.
- Preserve the LANGSMITH_TRACING opt-out. Keep export failures isolated. Use only synthetic trips for live checks and verify hosted readback before claiming success.

## Publication freeze

- Keep one React build served by FastAPI. Defer new features, including trains and buses. Keep the approved password policy and provider limits unchanged. Preserve the private original specification and Git milestone history.
- Verify a clean checkout using Python 3.11, Node 24 and PostgreSQL tools on PATH. Do not depend on editor runtimes, vendored test installations or private environment files. Follow README.md for clean installation, local test isolation and browser checks.
- Render uses the existing Neon database. Supply both matching Neon URLs as private server environment variables. Never provision a second database by default. Keep one worker and open public registration for the demo. Preserve session, ownership and quota checks. No invitation codes, email verification or new authentication services.
- Review staged files and run python .githooks/pre-commit. Check the production bundle separately. Keep screenshots limited to real application views with synthetic accounts. Record results in PLANS.md and keep docs/operations.md synchronized with configuration.
