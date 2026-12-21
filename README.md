# ThinkAway

**Think smart. Get away.**

Multi-Agent AI Travel Planning Platform

Plan a trip in plain English, review a draft and download the approved plan as an A4 PDF. A weather question takes a shorter route through the same graph. Prices are INR estimates. The app never makes reservations or payments.

**Try it** with “Plan a 4 day trip to Goa from Delhi in March, budget 40000, 2 people, beaches and food”. Ask for “more beaches, fewer temples on day 1”, reload the tab, then approve the draft. For a single service try “Cheap hotels in Pune for 2 nights”.

## The workspace

| Page | What you can do |
|---|---|
| / | Start a trip. The current tab retains your prompt during sign-in. |
| /register and /login | Create a private workspace or return to one. Passwords must contain 12–128 characters. |
| /dashboard | See saved, upcoming and pending counts, recent plans and quick starts. Upcoming counts completed trips starting today or later by server date. |
| /planner | Ask a question or plan a trip. See selected agents, data sources, estimates and draft revisions. |
| /trips and /trips/:id | Filter, reopen, approve, export or delete a saved plan. |
| /settings | Update your display name and check your account email. |

## Local setup

Use Python 3.11, PostgreSQL, Node 24 and npm. From the repository root in a VS Code terminal run the following once. Existing users can activate the existing tripmate environment instead.

```sh
conda env create -f environment.yml
conda activate thinkaway
python -m pip install -r requirements.txt
test -f .env || cp .env.example .env
npm --prefix frontend ci --ignore-scripts
```

### Terminal 1 — database and API

For a running database, set DATABASE_URL in .env and skip the source command. The optional local helper requires PostgreSQL CLI tools on PATH. It creates a cluster under ignored .work/pgdata with peer authentication, no TCP listener and two databases. It exports URLs for the current shell without modifying .env. Use the same PostgreSQL major version each time and retain the data directory to preserve saved plans.

```sh
conda activate thinkaway
source scripts/local-db.sh
export USE_MOCK_DATA=true OPENAI_API_KEY='' LANGSMITH_TRACING=false
export LLM_PROVIDER=openai MCP_TRANSPORT=stdio COOKIE_SECURE=false
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

FastAPI runs additive migrations, sets up the checkpointer and launches MCP. Wait for startup. To stop, press Ctrl+C and, if using the helper, run `pg_ctl -D "$PGDATA" stop -m fast`.

### Terminal 2 — development UI

```sh
curl -fsS http://127.0.0.1:8000/health
npm --prefix frontend run dev
```

Open [ThinkAway](http://127.0.0.1:5173). Vite proxies /api and /health without replacing the browser Host. Keep the same hostname throughout. Sign up using a test account. No paid keys or email delivery are needed.

### Single-service production build

```sh
npm --prefix frontend run build
```

The running backend serves frontend/dist at [port 8000](http://127.0.0.1:8000). Direct links to all eight pages resolve to the React shell. The API enforces account access independent of client routing. Libraries, Inter fonts and Lucide icons are bundled. Charts and PDF tooling are loaded on demand.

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
| app/accounts.py, db.py, trips.py, migrations/ | Sessions, additive PostgreSQL schema and owner-scoped trip summaries |
| frontend/src/ | React Router, shared layout, forms, API client, Recharts, sanitized Markdown and PDF export |
| frontend/tests/ | Node unit tests and Chrome integration |
| tests/ | Provider, graph, persistence, HTTP, resilience and browser checks |
| Dockerfile, render.yaml, .github/workflows/ | Packaging and automated verification |

## Configuration

See [.env.example](.env.example) for every default. Process variables override the file.

| Variables | Meaning |
|---|---|
| COOKIE_SECURE | Set true under HTTPS in production. False only for local HTTP. |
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

All mutations require the X-ThinkAway header with value 1. Browser requests must be same-origin. Use the React client for cookie handling. The API rejects cross-site fetch metadata, mismatched origins and unapproved requests without allowing cross-origin credentials. JSON request bodies are limited to 32 KiB. For authenticated integrations use the same cookie jar throughout.

| Method | Path | Behavior |
|---|---|---|
| GET | /health | Checks MCP and PostgreSQL. Startup fails if database setup fails. |
| POST | /api/register, /api/login | Submit email and password, plus name for registration. Issues a rotating HttpOnly session cookie. |
| GET | /api/session | Current account or null, demo and keyless flags. |
| PATCH | /api/account | Update name. |
| POST | /api/logout | Invalidate session and clear cookie. |
| POST | /api/plan | Submit query of 1–2000 characters. For clarification send the combined answer and original query with the same thread_id. |
| POST | /api/resume | Submit thread_id, approve or revise action, and feedback for revisions. Echo ETag in If-Match for duplicate protection. |
| GET | /api/state/{thread_id} | Restore an owned plan from the checkpoint. |
| GET | /api/trips | Current user’s trip summaries in creation order, newest first. |
| DELETE | /api/trips/{thread_id} | Permanently remove ownership and listing after UI confirmation. LangGraph records are retained. |

Responses extend the original plan fields with options, daily weather, revision metadata, version and actual agent statuses. Loading indicates a pending request. There is no simulated live execution. An unavailable cost source is listed as missing. Treat partial estimates accordingly.

Migrations run in version order under a transaction advisory lock. ta_migrations tracks applied files. ta_users, ta_sessions and ta_attempts are separate from ta_trips, which stores only owner, thread UUID, summary fields and timestamps. The saver retains graph outputs. No legacy anonymous record is automatically claimable. Back up the database before rollout.

## Verification

Use a separate test database. The following assumes the local helper above was sourced and the Conda environment is active. Set TEST_DATABASE_URL yourself if using a managed test instance. Browser tests require Chrome, Node 24 and port 18761.

```sh
python -m pip install pyflakes==3.2.0
python -m pip check
pyflakes app common mcp_server tests
npm --prefix frontend run lint
npm --prefix frontend test
npm --prefix frontend run build
DATABASE_URL="${TEST_DATABASE_URL:?Set a separate test database}" python -m pytest -q
DATABASE_URL="$TEST_DATABASE_URL" node frontend/tests/browser.cjs
```

Chrome deliberately aborts one request to exercise Retry. Automated tests persist synthetic accounts and plans. Repeated runs in quick succession can trigger the real authentication limiter. CI also builds and probes the container.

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
3. For manual setup create Render Postgres and a Docker web service in the same region. Set DATABASE_URL from the internal connection string, COOKIE_SECURE=true, USE_MOCK_DATA=true, MCP_TRANSPORT=stdio and health path /health. Preserve the public Host header at the proxy and terminate HTTPS at ingress. Let Render supply PORT. Configure optional secrets in the dashboard. Use a private service or access gate until abuse controls are in place.
4. Check /health, register, submit the Goa example, restart the web service, restore the draft and approve. Check a PDF download and optional LangSmith spans. Free web services can sleep when idle, delaying the first request. See [Blueprint fields](https://render.com/docs/blueprint-spec), [Postgres connections](https://render.com/docs/postgresql-creating-connecting) and [free service limits](https://render.com/docs/free).

## Existing installations

The project identifier is `thinkaway`. Existing installations can still use `conda activate tripmate` instead of creating a new environment. Existing .env values, including any LangSmith project override, take precedence. PostgreSQL databases `tripmate` and `tripmate_test`, Render database `tripmate-db`, MCP session alias `tripmate`, tool names and checkpoint thread IDs are unchanged. The historical source is `TripMate_AI_Build_Specification.pdf`. New exports use `ThinkAway_<destination>_<date>.pdf`.

## Design notes and security boundaries

- The sequential provider CLI and parallel MCP CLI are preserved in Git at 3baf52c. The current tree has one application per the consolidation request. Direct LangChain wrappers remain test fixtures. The supplied specification stays local.
- Recommendations, totals, the rounded 10% buffer and final Markdown assembly run in Python. This preserves prices and the approved text even when a model generates practical tips. Hotel costs assume one room. Mocks are illustrative, oriented toward Indian destinations and limited in natural language understanding. They do not verify availability. Check generated advice independently.
- The authorized workspace upgrade replaces the Jinja interface with one React application and adds first-party accounts. The original CLI and pre-migration frontend remain in Git history. Authentication changes access requirements for existing API clients.
- Passwords are hashed with Argon2id. Only digests of random session tokens are stored. Sessions expire after seven days. Production uses a Secure, HttpOnly, SameSite=Lax host cookie. Sign-in and registration have separate ten-minute limits of eight attempts per normalized email and sixty per client address. Configure trusted proxy handling and enforce additional gateway quotas before public use. Protect database backups and restrict trace access.
- Use one instance and one worker for resume coordination. Protect live API spending with quotas. Plan for retention and erasure of checkpoints, including deleted and historical trips. UI deletion revokes access without physically erasing checkpoint content. There is no email verification, recovery or third-party sign-in.
- MCP 1.x is pinned for compatibility. Browser A4 export uses rasterized pages. Very long trips may exceed canvas limits. The planner and export are lazy-loaded to keep the landing bundle smaller.
