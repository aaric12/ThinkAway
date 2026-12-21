# ThinkAway — Think smart. Get away.

**Multi-Agent AI Travel Planning Platform** · Python 3.11 · FastAPI · LangGraph · PostgreSQL · React

Travel planning often means reconciling flight prices, hotel totals, daily expenses and weather across separate tabs. ThinkAway turns a natural-language request into a saved, reviewable plan. Ask for one service or a complete itinerary, compare options in INR, revise the draft and export the approved plan as an A4 PDF.

[Open ThinkAway](https://thinkaway.onrender.com) · [Health](https://thinkaway.onrender.com/health) · [Provider activation guide](docs/operations.md#public-demo-provider-activation)

**Release scope** — Portfolio demonstration with open public registration. The local walkthrough requires no paid keys. Live results are snapshots. ThinkAway cannot book travel or accept payments.

![ThinkAway planner showing a simulated Delhi to Goa draft, flight options, agent status and review controls](docs/screenshots/planner.png)

[Run locally](#run-locally) · [Architecture](#architecture) · [Verification](#verification) · [Deployment](#deployment) · [API and operations](docs/operations.md)

## Try the workflow

1. Register a demo account. The dashboard lists your saved trips, upcoming dates and drafts awaiting approval.
2. Enter “Plan a 4 day trip to Goa from Delhi for 2 people, budget 45000, beaches and food.” Answer any clarification in the same conversation.
3. Review the route, price sources, weather, estimated expenses and day-by-day plan. Ask for “More beaches and fewer temples.” Revisions reuse saved search results.
4. Reopen the draft from **My Trips**, approve it and download the PDF. Try a weather-only request to see conditional routing.

![Dashboard showing the same draft awaiting approval](docs/screenshots/dashboard.png)

Both screenshots were captured in Chrome against the local application with a synthetic account, deterministic reasoning and simulated travel data.

## Run locally

Use a fresh Bash or Zsh terminal in the repository root. Install Python 3.11, Node 24 with npm and PostgreSQL server tools on PATH. CI uses PostgreSQL 16. The local helper needs a non-root macOS or Linux account and a writable checkout. Use WSL or an independently configured PostgreSQL database elsewhere.

~~~bash
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
npm --prefix frontend ci --ignore-scripts
npm --prefix frontend run build
test -f .env || (umask 077 && cp .env.example .env)
command -v initdb pg_ctl psql createdb
source scripts/local-db.sh
export LLM_PROVIDER=demo USE_MOCK_DATA=true LANGSMITH_TRACING=false
export MCP_TRANSPORT=stdio COOKIE_SECURE=false
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --no-access-log
~~~

Open [ThinkAway](http://127.0.0.1:8000) and check [health](http://127.0.0.1:8000/health). For hot reload, leave the API running and execute `npm --prefix frontend run dev` in a second terminal. Open http://127.0.0.1:5173. Vite proxies API requests to port 8000. For Conda, replace the first three commands with `conda env create -f environment.yml` and `conda activate thinkaway`.

The helper initializes a local, socket-only cluster under `.work/pgdata` and exports local URLs for `tripmate` and `tripmate_test`. Run it again in each new local backend shell. After stopping Uvicorn with Ctrl+C, use `pg_ctl -D "$PGDATA" stop` in the same shell to stop this cluster. For an existing local PostgreSQL instance, skip the helper and supply `DATABASE_URL` privately. Startup runs migrations. Keep tests on a separate local database.

## Architecture

~~~mermaid
flowchart LR
  UI["React + Vite • Router • Recharts"] -->|Same origin| API["FastAPI • sessions and trip ownership"]
  API --> Graph["LangGraph • async orchestration"]
  API --> DB[("PostgreSQL")]
  Graph -->|Checkpoints| DB
  Graph -->|LangChain| Model["Groq / OpenAI / keyless demo"]
  Graph --> Client["Async MCP client"]
  Client -->|stdio| Tools["FastMCP server"]
  Tools --> Data["SerpApi • Open-Meteo • mock providers"]
  Graph -. Optional telemetry .-> Trace["LangSmith"]
  UI --> PDF["Browser PDF export"]
~~~

FastAPI serves the compiled React application and API from one process. The UI uses plain CSS, Inter and Lucide. DOMPurify sanitizes rendered Markdown. The client discovers MCP tools by name and validates results with Pydantic. The default private stdio server starts and stops with the backend.

### Multi-agent workflow

~~~mermaid
flowchart TD
  Q[Request] --> G{Guardrail}
  G -->|Blocked| R[Refusal]
  G -->|Allowed| S{Supervisor}
  S -->|Missing details| C[Clarification]
  C -->|Same thread| Q
  S -->|Selected searches| P[Parallel flight, hotel and weather agents]
  P --> J[Collect results]
  S -->|No searches| N{Next selected stage}
  J --> N
  N --> B[Budget]
  N --> I[Itinerary]
  N --> F[Final response]
  B --> I
  B --> F
  I --> H{Checkpoint and human review}
  H -->|Revise| I
  H -->|Approve or limit reached| F
~~~

| Responsibility | Implementation |
|---|---|
| Guardrail and supervisor | Check scope, extract constraints, resolve ambiguities and select only needed agents. |
| Flight and hotel | `search_flights` and `search_hotels` retrieve options. The server validates routes, dates and party size. |
| Weather | `get_weather` uses destination coordinates. `geocode_destination` is also exposed through MCP. Future dates beyond the forecast window use labelled historical estimates when available. |
| Budget | `get_local_costs` provides estimates. Python calculates totals and a rounded 10% buffer. Incomplete quotes produce partial estimates. |
| Itinerary and review | LangGraph interrupts before finalization. Up to three revisions reuse stored options. Reaching the limit does not grant approval. |
| Final response | Assemble available results, preserve approved text and surface missing or failed services. The browser exports `ThinkAway_<destination>_<date>.pdf`. |

### Database and API

Versioned SQL migrations create accounts, hashed sessions, authentication attempts, owner-scoped trip summaries and persistent quota counters. LangGraph stores workflow state separately through `AsyncPostgresSaver`. A thread UUID links the records. Restoring a trip requires its owner's session.

Use `POST /api/register` or `/api/login`, then `POST /api/plan`. Retrieve `GET /api/state/{thread_id}` and send its `ETag` as `If-Match` on `POST /api/resume`. Use `GET /api/trips` for saved summaries. Mutations require `X-ThinkAway: 1` and same-origin browser requests. See the [full endpoint table](docs/operations.md#api-and-recovery).

### Environment and observability

| Server configuration | Purpose |
|---|---|
| `LLM_PROVIDER`, `MODEL_NAME` | `demo`, `groq` or `openai`. A blank model selects the provider default. Set only the required private `GROQ_API_KEY` or `OPENAI_API_KEY`. |
| `USE_MOCK_DATA`, `SERPAPI_KEY` | Independent of reasoning. Set false and provide the key for Google Flights and Hotels. Open-Meteo supplies weather. Local expenses remain estimates. |
| `LANGSMITH_TRACING`, `LANGSMITH_PROJECT`, `LANGSMITH_API_KEY`, `LANGSMITH_ENDPOINT` | Optional content-free spans for routing, latency, MCP, retries, reported tokens and review. Use the workspace endpoint and project ThinkAway. Export is best effort. |
| `COOKIE_SECURE`, `MCP_TRANSPORT`, `PORT` | Use secure cookies over HTTPS and private stdio tools. Docker listens on the injected port, default 8000. |

[Environment template](.env.example) · [Quota defaults, source attribution, live verification and security review](docs/operations.md)

## Repository structure

~~~text
app/                 FastAPI entry point, accounts, graph, nodes, SQL migrations
common/              Configuration, schemas, model factory, providers, metering
mcp_server/          FastMCP travel tools
frontend/            React pages, shared UI, API service, styles and browser tests
scripts/             Local database helper and optional Groq verification
tests/               Python regression and integration tests
docs/                Operations reference and application screenshots
.github/workflows/   CI including Docker smoke test
.githooks/           Optional local index check also run by CI
Dockerfile           Multi-stage UI build and non-root Python runtime
render.yaml          One Docker web service using existing Neon
~~~

The sequential CLI and parallel MCP prototype remain in Git at `3baf52c`. The supervised graph consolidated them into one application. React and first-party accounts supersede the original template UI. The source specification stays local. Database names, the `tripmate` MCP alias and checkpoint identifiers remain compatible. Root npm files and `neon.ts` are optional Neon tooling. Normal startup requires only the frontend npm installation.

## Verification

Use a fresh local shell with Chrome installed. Never run these fixtures against Neon. The browser test starts its own backend on port 18761.

~~~bash
source .venv/bin/activate
source scripts/local-db.sh
export DATABASE_URL="${TEST_DATABASE_URL:?Local test database required}"
python -m pip install pyflakes==3.2.0 black==26.12.0
python -m pip check
pyflakes app common mcp_server scripts tests .githooks/pre-commit
black --check app common mcp_server scripts tests .githooks/pre-commit
npm --prefix frontend run lint
npm --prefix frontend test
npm --prefix frontend run build
python -m pytest -q
node frontend/tests/browser.cjs
npm --prefix frontend audit
npm audit
git diff --check
~~~

### GitHub Actions

The published repository is [ThinkAway](https://github.com/aaric12/ThinkAway). [Verify ThinkAway](.github/workflows/ci.yml) runs two independent jobs on pushes, pull requests and manual dispatch. Neither job requires repository secrets.

- **verify** checks the Git index, Python dependencies, npm lockfiles, linting, build, automated suites and Chrome workflow against a runner-local PostgreSQL 16 service.
- **docker** builds the multi-stage image and starts it on port 8090 with a 512 MiB memory limit, no additional swap, 0.1 CPU and disposable PostgreSQL 16 on an internal Docker network. No ports are published. It waits for Docker health checks, then [tests the running service](scripts/container_smoke.py) over loopback, including compiled assets, login, draft restoration and approval. HTTP-only test cookies are confined to this smoke test.

Both jobs use simulated travel data and keyless planning with tracing disabled. Require both jobs to pass for the exact commit before releasing it. The workflow does not publish an image or deploy the application.

## Deployment

### Existing Neon PostgreSQL

Back up the target before startup and check migration permissions. Set `THINKAWAY_DB=neon` in the launch environment for direct connections or `neon-pooled` for the pooler. Supply both `NEON_DIRECT_URL` and `NEON_POOLED_URL` for the same endpoint, database and role. ThinkAway verifies hostnames and certificates. It rejects incomplete environment pairs. The hosted profile overrides `DATABASE_URL`. No local accounts are copied.

For local hosted use, keep both raw assignments in a private `.env.neon` file with mode 600. Use a fresh shell, skip the local helper and start Uvicorn as above with the hosted selector exported. Do not rerun Neon initialization.

### Docker

Use a dedicated demo database for smoke tests. The following binds only to loopback for local HTTP and runs startup migrations on the selected database.

~~~bash
docker build -t thinkaway .
docker run --rm -p 127.0.0.1:8000:8000 --env-file .env.neon \
  -e THINKAWAY_DB=neon -e COOKIE_SECURE=false -e LLM_PROVIDER=demo \
  -e USE_MOCK_DATA=true -e LANGSMITH_TRACING=false thinkaway
# In another terminal
curl -fsS http://127.0.0.1:8000/health
~~~

### Render Free demonstration

[render.yaml](render.yaml) requests one Singapore **Free** Docker web service. FastAPI serves React and runs one Uvicorn worker with one private stdio MCP subprocess. There is no separate static host, worker, database, persistent disk or Redis service. Service auto-deploys are off. The Docker command reads Render's injected `PORT`.

**Verified in CI.** [Run 50903916696](https://github.com/aaric12/ThinkAway/actions/runs/50903916696) passed 130 backend tests, six frontend tests and the Chrome workflow. The Docker smoke test passed under 0.1 CPU and 512 MiB with no extra swap. The application container peaked at 203,055,104 bytes (about 194 MiB) during that run. This was one synthetic journey with local PostgreSQL. Render cold starts, live Neon latency and concurrent traffic remain unmeasured.

**Zero-cost gate.** Use a free Hobby workspace with no payment method, no add-ons and enough remaining free usage. [Render's Free limits](https://render.com/docs/free) include shared instance hours, bandwidth and build minutes. Excess bandwidth or builds can incur charges with a payment method. Accept suspension or disabled builds instead. Check the existing Neon project's plan, usage and overage settings independently. Stop if a payment method, upgrade or any charge is required. A free web service cannot guarantee a zero total bill on a separately billed workspace or database.

**Public access.** Anyone may register and sign in. Planning and saved trips require a session and ownership checks. Registration and login throttles and planning quotas remain active. Mock mode changes data sources and does not restrict signups. Use synthetic trip details and a unique password.

#### Initial setup for a new deployment

1. Review the gates above and back up the existing Neon database. Startup applies additive migrations. Do not create another database.
2. In the [Render Dashboard](https://dashboard.render.com/), choose **New → Blueprint** and connect **aaric12/ThinkAway**. Select branch **main**, name **thinkaway** and root path **render.yaml**. Follow the [Blueprint setup guide](https://render.com/docs/infrastructure-as-code).
3. Set the three dashboard mode switches to the initial values below. Enter the two **values only** from private `.env.neon` in the corresponding Render secret fields. Never paste the file, surrounding quotes or the variable names into the value fields. Use the same Neon endpoint, role and database. Copy nothing from `.env` for this demo.
4. Check the proposed resources and settings below. Require exactly one Free web service in Singapore at $0, one instance, no extras and no provider keys. If Free is unavailable, stop. Turn off Blueprint **Auto Sync** separately from the service's auto-deploy setting. Confirm the setting in the Blueprint dashboard before any future pushes.
5. Only when authorized, choose **Deploy Blueprint**. Verify HTTPS and `GET /health` returning `{"status":"ok"}`. Test a synthetic account, draft restoration after restart, approval and PDF export. Keep live services disabled.

| Render variable | Source |
|---|---|
| `NEON_DIRECT_URL`, `NEON_POOLED_URL` | Private values from `.env.neon`, supplied at setup |
| `THINKAWAY_DB=neon`, `COOKIE_SECURE=true`, `LOW_MEMORY_MODE=true` | Blueprint |
| `MCP_TRANSPORT=stdio` | Blueprint |
| `LLM_PROVIDER=demo`, `USE_MOCK_DATA=true`, `LANGSMITH_TRACING=false` | Initial dashboard settings only. Existing values survive Blueprint sync. |
| `PORT` | Provided by Render |

Do not set `DATABASE_URL`, `GROQ_API_KEY`, `OPENAI_API_KEY`, `SERPAPI_KEY` or `LANGSMITH_API_KEY` for this profile. Never use `VITE_*` for secrets.

Free services sleep after 15 idle minutes. Allow roughly a minute or longer for the first load. No keep-alive process is needed. The small-instance profile caps application and checkpoint pools at three and two connections respectively, limits concurrent Argon2id operations to two and allows at least 60 seconds for MCP startup. Hosted pools check connections on checkout and replace broken connections. During a cold database wake-up, health can temporarily return 503. Wait for recovery and check My Trips before resubmitting a request. The local filesystem is ephemeral. PostgreSQL holds saved trips and checkpoints.

## Security and limitations

- Argon2id, seven-day HttpOnly sessions, CSRF checks, owner checks and conditional review writes protect account operations. Registration is open to anyone who can reach the site. The approved 6–12 character password rule and lack of recovery remain limitations for a public demo. Use a unique demo password and avoid personal data.
- PostgreSQL enforces account, authentication, concurrency, daily and monthly limits. Cached searches avoid outbound charges. Token reservations reconcile with reported usage. Review [suggested demo limits](docs/operations.md#public-demo-provider-activation) against actual provider allowances.
- Before staging, inspect `git status --short`. Enable the optional local check with `git config --local core.hooksPath .githooks` if no other hooks are configured. Run `python .githooks/pre-commit` after staging. It checks the index for private paths and common credential patterns. Review changes manually and enable repository push protection where available. Local hooks can be bypassed.
- Future work includes checkpoint erasure and retention policies, verified account recovery and more robust pagination for long rasterized PDFs. Removing a saved trip currently revokes access while checkpoints remain. Hotel estimates assume one room. Train and bus planning remain deferred.
