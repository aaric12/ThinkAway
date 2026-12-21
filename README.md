# ThinkAway

**Think smart. Get away.**

Multi-Agent AI Travel Planning Platform

Plan a trip in plain English, review a draft and download the approved plan as an A4 PDF. A weather question takes a shorter route through the same graph. Prices are INR estimates. The app never makes reservations or payments.

**Try it** with “Plan a 4 day trip to Goa from Delhi in March, budget 40000, 2 people, beaches and food”. Ask for “more beaches, fewer temples on day 1”, reload the tab, then approve the draft. For a single service try “Cheap hotels in Pune for 2 nights”.

## Local setup

Use Python 3.11, Conda and a running PostgreSQL database with permission to create checkpoint tables. In the repository root, using a VS Code terminal with zsh or bash, run

```sh
conda env create -f environment.yml   # first installation only
conda activate thinkaway
python -m pip install -r requirements.txt
test -f .env || cp .env.example .env
createdb tripmate   # only for a new local database with PostgreSQL CLI installed
```

Set DATABASE_URL in the local .env to your own PostgreSQL URL. The example assumes the current local user has access. Keep .env private. Start with simulated data and no paid calls.

```sh
conda activate thinkaway
USE_MOCK_DATA=true OPENAI_API_KEY='' LANGSMITH_TRACING=false uvicorn app.main:app
```

Open [the planner](http://127.0.0.1:8000) and check `curl -fsS http://127.0.0.1:8000/health` in another terminal. The app creates checkpoint tables and starts MCP automatically. With .env configured, `uvicorn app.main:app` is sufficient. The browser needs access to cdnjs for the pinned, integrity-checked Markdown, sanitization and export libraries. There is no frontend build.

### Optional project-local database on macOS

For an isolated development database, put PostgreSQL 18 tools on PATH and run this from the repository root instead of the default createdb command. This uses a private Unix socket, peer authentication and no TCP listener. The database lives under ignored .work/pgdata. Keep that directory to preserve drafts. The shell overrides DATABASE_URL without editing .env.

```sh
export PGDATA="$PWD/.work/pgdata" PGHOST="$PWD/.work" PGPORT=55321
mkdir -p "$PGHOST"
if [ ! -f "$PGDATA/PG_VERSION" ]; then
  initdb -D "$PGDATA" --auth-local=peer --auth-host=reject -E UTF8 --locale=C
fi
pg_ctl -D "$PGDATA" status >/dev/null || pg_ctl -D "$PGDATA" -l "$PGDATA/server.log" -o "-k '$PGHOST' -p $PGPORT -c listen_addresses=''" start
psql -d postgres -Atc "SELECT 1 FROM pg_database WHERE datname='tripmate'" | grep -qx 1 || createdb tripmate
export DATABASE_URL="postgresql:///tripmate?host=$PGHOST&port=$PGPORT"
USE_MOCK_DATA=true OPENAI_API_KEY='' LANGSMITH_TRACING=false MCP_TRANSPORT=stdio python -m uvicorn app.main:app
```

Stop Uvicorn with Ctrl+C, then run `pg_ctl -D "$PGDATA" stop -m fast`. For tests on this cluster create tripmate_test once using `createdb tripmate_test` and replace the test URL below with `"postgresql:///tripmate_test?host=$PGHOST&port=$PGPORT"`.

## Architecture

FastAPI owns the asynchronous PostgreSQL saver and the MCP session for the lifetime of one Uvicorn worker. LangGraph schedules independent tools in one step. The supervisor repairs dependencies before fan-out. The join runs once. Each domain writes a different state key. Interrupts persist across process restarts. A revision repeats only the itinerary stage. After three revisions a fourth change request finalizes the latest draft with a notice.

Generated with `build_graph([], InMemorySaver()).get_graph().draw_mermaid()` for visualization. Production uses AsyncPostgresSaver.

```mermaid
---
config:
  flowchart:
    curve: linear
---
graph TD;
	__start__([<p>__start__</p>]):::first
	guardrail(guardrail)
	supervisor(supervisor)
	refuse(refuse)
	clarify(clarify)
	itinerary(itinerary)
	final_response(final_response)
	collect(collect)
	flight(flight)
	hotel(hotel)
	weather(weather)
	budget(budget)
	human_review(human_review)
	__end__([<p>__end__</p>]):::last
	__start__ --> guardrail;
	budget -.-> final_response;
	budget -.-> itinerary;
	collect -.-> budget;
	collect -.-> final_response;
	collect -.-> itinerary;
	flight --> collect;
	guardrail -.-> refuse;
	guardrail -.-> supervisor;
	hotel --> collect;
	human_review -.-> final_response;
	human_review -.-> itinerary;
	itinerary --> human_review;
	supervisor -.-> budget;
	supervisor -.-> clarify;
	supervisor -.-> final_response;
	supervisor -.-> flight;
	supervisor -.-> hotel;
	supervisor -.-> itinerary;
	supervisor -.-> weather;
	weather --> collect;
	clarify --> __end__;
	final_response --> __end__;
	refuse --> __end__;
	classDef default fill:#f2f0ff,line-height:1.2
	classDef first fill-opacity:0
	classDef last fill:#bfb6fc

```

| Location | Responsibility |
|---|---|
| app/main.py | ASGI entry point, lifespan, validation, health, resume coordination |
| app/graph.py, state.py, nodes/, prompts.py | Routing, reducers, guardrail, supervisor, specialized agents and human review |
| app/mcp_client.py, mcp_server/server.py | LangChain MCP adapter, FastMCP discovery and five typed tools |
| common/ | Frozen settings, model factory, contracts, extraction and async providers |
| app/templates/, app/static/ | Jinja2, CSS, vanilla JS, marked, DOMPurify and html2pdf |
| tests/ | Provider, graph, persistence, HTTP, resilience and browser checks |
| Dockerfile, render.yaml, .github/workflows/ | Packaging and automated verification |

## Configuration

See [.env.example](.env.example) for every default. Process variables override the file.

| Variables | Meaning |
|---|---|
| DATABASE_URL | Required PostgreSQL connection. Use Render's internal URL in the same region. Require TLS with sslmode=require for external connections. |
| USE_MOCK_DATA | Defaults to true. Deterministic travel data. The keyless fallback uses rules and templates. |
| LLM_PROVIDER, MODEL_NAME, OPENAI_API_KEY | openai and gpt-4o-mini by default. A supplied OpenAI key enables paid model calls even with simulated providers. Other providers need their LangChain integration installed. |
| SERPAPI_KEY | Enables Google Flights and Hotels via SerpAPI when mocks are off. Missing key falls back to labeled demo data. Real weather uses Open-Meteo and previous-year observations beyond the forecast window. |
| AMADEUS_CLIENT_ID, AMADEUS_CLIENT_SECRET | Reserved by the specification. This implementation uses SerpAPI. Leave both blank. |
| MCP_TRANSPORT, MCP_SERVER_URL | stdio by default. For local HTTP run `MCP_TRANSPORT=streamable-http python -m mcp_server.server` separately, then set the same transport for Uvicorn and use http://127.0.0.1:8001/mcp. Keep tools private. |
| LANGSMITH_TRACING, LANGSMITH_API_KEY, LANGSMITH_PROJECT | Opt in with true and a secret key. Look for trip_plan runs in the configured project (default thinkaway). Check tags, node spans and tool metadata using synthetic prompts first. Inputs and outputs are hidden. |
| TOOL_TIMEOUT_SECONDS, MAX_REVISIONS | 25 per tool and 3 changes. Graph requests have a 120 second deadline. HTTP providers retry transient failures twice. Model calls retry once. |
| DEFAULT_CURRENCY, PORT | INR only. Docker reads PORT or defaults to 8000. For bare Uvicorn pass --port explicitly to override 8000. |

## API and recovery

| Method | Path | Behavior |
|---|---|---|
| GET | / | Planner |
| GET | /health | 200 when PostgreSQL and MCP respond, otherwise 503. Database setup failure aborts startup. |
| POST | /api/plan | JSON query of 1–2000 characters. For clarification send the combined original query and answer with the same thread_id. |
| POST | /api/resume | JSON thread_id, action (approve or revise), and feedback for revisions. Send the pending ETag back as If-Match to make retries safe. |
| GET | /api/state/{thread_id} | Restore the last response and pending version. The UI saves the ID in sessionStorage. |

```sh
curl -i http://127.0.0.1:8000/api/plan -H 'Content-Type: application/json' \
  -d '{"query":"Plan 3 days in Goa from Delhi, budget 35000"}'
```

Responses include thread_id, status, message, draft, constraints, budget, routing and errors. Status is blocked, clarify, awaiting_approval, completed or error. X-Revision carries the current counter. Unknown threads and unversioned resumes without a pending review return 404. Invalid fields return 422. Send JSON with Content-Length up to 32 KiB. A failed provider contributes zero for missing costs and adds a warning. Treat partial estimates accordingly.

## Verification

Use an isolated PostgreSQL database. Tests persist synthetic threads. Never use a production database.

```sh
conda activate thinkaway
createdb tripmate_test  # once
export DATABASE_URL=postgresql://localhost:5432/tripmate_test
export USE_MOCK_DATA=true OPENAI_API_KEY='' LANGSMITH_TRACING=false
python -m pip install pyflakes==3.2.0
python -m pip check
python -m pytest -q
pyflakes app common mcp_server tests
node --check app/static/js/app.js
# Optional browser QA requires Node 20+, Google Chrome and network access to cdnjs
npm install --no-save --no-package-lock playwright-core@1.62.1
node tests/browser.cjs
```

The browser test starts and restarts Uvicorn on port 18761, checks 360px layout, clarification, sanitized feedback, review, approval, PDF downloads and simulated network failure. The deliberate aborted request may appear in the console. Python tests exercise all routing masks, a parallelism barrier, real stdio MCP, mock failures, PostgreSQL restarts and revision limits. CI also builds and probes the image.

## Docker

Use a database reachable from the container. On Docker Desktop replace localhost in the database URL with host.docker.internal for a host database. Supply DATABASE_URL through the shell or a secret manager. The container does not include .env.

```sh
docker build -t thinkaway .
docker run --rm --name thinkaway -p 8000:8000 -e PORT=8000 -e DATABASE_URL -e USE_MOCK_DATA=true thinkaway
# In another terminal
curl -fsS http://127.0.0.1:8000/health
```

## Publishing and Render

1. Review `git status --short` and `git log --oneline`. Create an empty GitHub repository named `ThinkAway`. Set `REPO_URL` to its SSH URL, then run `git remote add origin "$REPO_URL"` and `git push -u origin main`. Require the Verify ThinkAway workflow to pass.
2. In Render select New → Blueprint, connect the repository and review [render.yaml](render.yaml). The proposed Singapore Starter web service and Basic database are **paid resources**. Review costs before applying. The Blueprint connects the internal database URL, disables external database access and selects one instance, stdio and /health. Automatic redeploys are disabled.
3. For manual setup create Render Postgres and a Docker web service in the same region. Set DATABASE_URL from the internal connection string, USE_MOCK_DATA=true, MCP_TRANSPORT=stdio and health path /health. Let Render supply PORT. Configure optional secrets in the dashboard. Use a private service or access gate until abuse controls are in place.
4. Check /health, submit the Goa example, restart the web service, restore the draft and approve. Check a PDF download and optional LangSmith spans. Free web services can sleep when idle, delaying the first request. See [Blueprint fields](https://render.com/docs/blueprint-spec), [Postgres connections](https://render.com/docs/postgresql-creating-connecting) and [free service limits](https://render.com/docs/free).

## Existing installations

The project identifier is `thinkaway`. Existing installations can still use `conda activate tripmate` instead of creating a new environment. Existing .env values, including any LangSmith project override, take precedence. PostgreSQL databases `tripmate` and `tripmate_test`, Render database `tripmate-db`, MCP session alias `tripmate`, tool names and checkpoint thread IDs are unchanged. The historical source is `TripMate_AI_Build_Specification.pdf`. New exports use `ThinkAway_<destination>_<date>.pdf`.

## Design notes and security boundaries

- The sequential provider CLI and parallel MCP CLI are preserved in Git at 3baf52c. The current tree has one application per the consolidation request. Direct LangChain wrappers remain test fixtures. The supplied specification stays local.
- Recommendations, totals, the rounded 10% buffer and final Markdown assembly run in Python. This preserves prices and the approved text even when a model generates practical tips. Hotel costs assume one room. Mocks are illustrative, oriented toward Indian destinations and limited in natural language understanding. They do not verify availability. Check generated advice independently.
- The request classifier is a relevance filter, not an authorization system. No login is provided. A UUID is a bearer capability for reading and changing a trip. Protect it like a secret. Do not collect passport or payment details. Keep checkpoint storage private, set a retention policy, redact proxy logs and restrict trace access. Tracing metadata includes thread IDs. Review third-party data handling before enabling live providers.
- Use exactly one worker and one replica for process-local resume locks. Submit the current version on each review. Before public exposure add gateway rate limits, request quotas and spending caps. Use shared locking before scaling horizontally. Avoid sharing real itineraries on an anonymous demo. TLS belongs at the ingress.
- MCP 1.x is pinned because the adapter requires a version below 2. The default stdio session starts once per process. Restart the service after changing tools or if the session fails. A4 export is client-side and rasterized. Very long plans may exceed browser canvas limits.
