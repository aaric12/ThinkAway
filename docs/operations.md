# ThinkAway operations guide

[Setup and architecture](../README.md)

## Configuration

See [.env.example](../.env.example) for every default. Process variables override the file.

| Variables | Meaning |
|---|---|
| COOKIE_SECURE | Set true under HTTPS in production. False only for local HTTP. |
| DATABASE_URL | Local PostgreSQL connection. Use the Neon profile for deployment. |
| THINKAWAY_DB, NEON_DIRECT_URL, NEON_POOLED_URL | Select neon or neon-pooled in the process environment. Supply both matching server secrets together. The local fallback is .env.neon. Both modes enforce verify-full TLS. |
| USE_MOCK_DATA | Defaults to true. Selects simulated travel data independently of the reasoning provider. |
| LLM_PROVIDER, MODEL_NAME | openai defaults to gpt-4o-mini, groq to openai/gpt-oss-20b. Leave MODEL_NAME blank for the selected default. Use demo for deterministic reasoning. |
| OPENAI_API_KEY, GROQ_API_KEY | Server-only keys for the selected provider. OpenAI without a key retains keyless planning. Groq requires a key. |
| SERPAPI_KEY | Required for live Google Flights and Google Hotels. Missing or rejected keys leave the relevant quotes unavailable. Open-Meteo works independently. |
| SEARCH_CACHE_SECONDS | 300 by default for successful searches. Airport and geocoding lookups use one hour. |
| AMADEUS_CLIENT_ID, AMADEUS_CLIENT_SECRET | Reserved by the specification. This implementation uses SerpAPI. Leave both blank. |
| MCP_TRANSPORT, MCP_SERVER_URL | stdio by default. For local HTTP run `MCP_TRANSPORT=streamable-http python -m mcp_server.server` separately, then set the same transport for Uvicorn and use http://127.0.0.1:8001/mcp. Keep tools private. |
| LANGSMITH_TRACING, LANGSMITH_API_KEY, LANGSMITH_PROJECT | Opt in with true, a private workspace key and project ThinkAway. See observability below. |
| TOOL_TIMEOUT_SECONDS, MAX_REVISIONS | 25 per tool and 3 changes. Graph requests have a 120 second deadline. HTTP providers retry transient failures twice. Model calls retry once. |
| DEFAULT_CURRENCY, PORT | INR only. Docker reads PORT or defaults to 8000. For bare Uvicorn pass --port explicitly to override 8000. |

### Quotas and spending controls

The values below are application safety defaults. Check each provider dashboard and set lower caps if your key has less capacity, is shared, or has already been used this month. Use the backend environment or ignored .env and restart the service. The application does not discover subscription tiers or import usage from outside ThinkAway.

| Environment variable | Default | Scope |
|---|---:|---|
| PLANS_PER_10_MIN | 20 | Per account, fixed ten-minute window beginning with the first attempt |
| LIVE_PLANS_PER_10_MIN | 6 | Lower ceiling for that window when either reasoning or travel data is live |
| PLANS_PER_DAY | 50 | Admitted writes per account until midnight UTC |
| MAX_CONCURRENT_WORKFLOWS | 4 | Active planning or review requests sharing this database |
| MAX_WORKFLOW_TOKENS | 64000 | Input plus output, across one trip thread including clarification, retries and review |
| REGISTER_IP_PER_10_MIN / REGISTER_EMAIL_PER_10_MIN | 60 / 8 | Registration attempts by client address and normalized email |
| LOGIN_IP_PER_10_MIN / LOGIN_EMAIL_PER_10_MIN | 60 / 8 | Login attempts. Password changes use the same thresholds with independent counters |
| SERPAPI_PER_MINUTE / OPEN_METEO_PER_MINUTE | 12 / 60 | Rolling minute for travel requests across MCP processes |
| SERPAPI_PER_DAY / SERPAPI_PER_MONTH | 20 / 100 | Flights, airport lookups and hotels combined |
| OPEN_METEO_PER_DAY / OPEN_METEO_PER_MONTH | 500 / 5000 | Geocoding, forecasts and historical weather combined |
| GROQ_PER_DAY / GROQ_PER_MONTH | 250 / 3000 | Groq HTTP attempts |
| OPENAI_PER_DAY / OPENAI_PER_MONTH | 250 / 3000 | OpenAI HTTP attempts |

Daily and monthly windows use the PostgreSQL UTC calendar. Zero disables new use under the corresponding new ceiling. Existing rolling-minute and live ten-minute settings require positive values. Limits apply to the authenticated API and its MCP services. Keep the MCP service private. Operator diagnostics such as scripts.verify_groq, other apps using your keys, and LangSmith telemetry are outside the planner's model counters.

- **Admission.** Both POST /api/plan and POST /api/resume use an account allowance, including retried submissions. Demo and live ten-minute windows are separate. Daily usage spans both. Reading saved trips and checkpoints does not spend planning or provider quota. Review never refetches travel data. AI revision checks, rewriting and final advice still consume model quota. A full limit returns HTTP 429 or an unavailable service warning for partial travel results.
- **Atomicity.** Startup applies the additive 003_quotas.sql migration through the existing migration runner. PostgreSQL serializes short admission transactions. A lease protects each active thread and expires after 135 seconds if a worker dies, beyond the 120-second planning deadline. No lease is held while waiting for human input. Retain the existing single-worker recommendation for application coordination.
- **Metering.** Each provider has a PostgreSQL row lock for its rolling window, cooldown and calendar checks. Retries consume requests. Cached results do not. Daily rows also supply monthly totals. Counters record authorized HTTP dispatch attempts, including failures and timeouts. A crash between authorization and network delivery can leave a conservative charge. These are operational counters, not invoices.
- **Tokens.** Before Groq or OpenAI dispatch, reserve the serialized UTF-8 request size in bytes plus 1,024 for framing and the maximum completion allowance. This intentionally conservative estimate can reject a request early. Actual tokenization and hidden model overhead are provider-controlled. Reconcile against reported total tokens when available. If usage is missing, retain the reservation without inventing reported tokens. Use provider-side spending limits as a second safeguard.
- **MCP.** Stdio workers request approval after cache lookup through a capability-protected loopback connection. No application database password is sent to the child. A separately launched private HTTP MCP server must use the same migrated PostgreSQL database and provider limits. Start FastAPI once to initialize tables before enabling live HTTP tools. Accounting failures block new outbound calls.

Inspect aggregate use with a read-only query. The counters do not store prompts, URLs or credentials.

```sql
SELECT provider, day, requests, reported_tokens
FROM ta_provider_days
ORDER BY day DESC, provider;
```

### Groq inference

Install the pinned packages with `python -m pip install -r requirements.txt`. Set `GROQ_API_KEY` privately in the existing ignored `.env` or a server secret manager. Never use a Vite variable for it. Stop any previous API process. From the activated environment at the project root, use these settings to override the local demo commands and any previous OpenAI model.

```sh
export LLM_PROVIDER=groq MODEL_NAME=openai/gpt-oss-20b
export USE_MOCK_DATA=true MCP_TRANSPORT=stdio LANGSMITH_TRACING=false
python -m scripts.verify_groq
# With DATABASE_URL configured or after sourcing scripts/local-db.sh
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

The optional verification command makes real billable model requests using synthetic travel details, local MCP tools, simulated prices and in-memory checkpoints. It checks a full draft, over-budget advice, revision without new searches, approval and final output. The regular pytest suite intercepts Groq HTTP requests and needs no key. Switch back with `export LLM_PROVIDER=demo` and restart the server. For OpenAI set `LLM_PROVIDER=openai`, `MODEL_NAME=gpt-4o-mini` and its own key. The workspace identifies the reasoning mode separately from live or simulated searches. Saved results retain their own source labels.

Use a model supporting [tool use](https://console.groq.com/docs/model/openai/gpt-oss-20b) and [JSON Schema responses](https://console.groq.com/docs/structured-outputs). Guardrail and supervisor responses use separate Pydantic-validated requests. The supervisor extracts constraints in the same call as routing. Flight, hotel and weather each request a single tool call. Python uses normalized arguments and validates the provider results. Budget suggestions run only over budget. The model selects activity themes for drafts and revisions and suggests precautions. Python renders bounded suggestions, dates and financial figures. No attraction directory or road routing service verifies local access, distances or transfer times.

Model calls have a per-attempt timeout and at most one retry for transient failures or malformed responses. Access denials fail immediately. Exhausted model retries after an upstream 429 return HTTP 429 with a retry-later message. A failed model request never switches to demo reasoning. Only provide trip details in prompts and feedback. Selected model providers receive those details. Account records and cookies stay on the server. Redaction of obvious contact information and credentials in free text is best effort.

### Live travel data

Store `SERPAPI_KEY` in the ignored server .env file or secret manager. Keep your model configuration unchanged. In Terminal 1 after activating the environment and setting DATABASE_URL, replace the demo exports with the following.

```sh
export USE_MOCK_DATA=false MCP_TRANSPORT=stdio
export LLM_PROVIDER=groq MODEL_NAME=openai/gpt-oss-20b
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Set `USE_MOCK_DATA=true` and restart for deterministic travel data. Set `LLM_PROVIDER=demo` separately for deterministic reasoning. With HTTP MCP, restart both services using matching data settings and keep the server private. The stdio child receives the travel key and limits, never model credentials or database secrets.

- [Google Flights via SerpApi](https://serpapi.com/google-flights-api) returns a party fare for the requested journey. A one-way search omits the return date. Round trips include it and show the outbound schedule only. No second fare is added. Party totals are retained directly and divided only for display. For 1–9 adult travelers use city names qualified by country or uppercase IATA codes. Goa, India searches GOI and GOX. Uppercase GOA is Genoa. Unresolved airports prompt a clarification or a request to retry.
- A flight search distinguishes the starting city from the departure airport. “Find a flight from Bhilai to Bengaluru from Raipur” searches RPR → BLR, excluding the transfer to Raipur. Specify a return date for a round trip. A flight-only request with no dates uses a one-way search 30 days ahead. The planner displays the searched route and omits generic trip tips. Missing required results prompt a correction or retry. The team panel distinguishes skipped services, clarification requests, failures, unavailable results and completed work.
- Keep arrival airports separate from final destinations. For example, “fly from Delhi to Mumbai then drive to Alibag, Maharashtra” uses Mumbai for the flight and Alibag for accommodation and weather. Confirm uncertain airports with an airport city or IATA code. In a full plan you can answer “skip flights” to keep the stay and see an incomplete budget. An airport candidate is not a verified road connection.
- [Google Hotels via SerpApi](https://serpapi.com/google-hotels-api) uses the requested guests and one stay between check-in and check-out. The quoted total is preferred to multiplying rounded nightly figures for the same tax basis. Nightly displays average the stay. Tax-inclusive quotes take precedence. Where only a nightly figure exists, the estimated stay is labeled. Never add tax twice. Guest counts are treated as adults. No room splitting or child fares. Recommendations favor highly rated stays within 35% of the trip budget, or cheaper options for budget style.
- [Open-Meteo](https://open-meteo.com/en/docs) supplies local-day forecasts up to 16 days including today. Missing dates are reported. [Historical weather](https://open-meteo.com/en/docs/historical-weather-api) for an earlier matching season is a single-year proxy for later trips, with dates printed separately from forecasts. It is not a long-term normal. Panjim represents Goa and Kochi represents Kerala for state-level requests. Geocoding uses [GeoNames](https://www.geonames.org/) via Open-Meteo. For a qualified valley, town or village without a direct match, one additional lookup can use a region-matched settlement as an explicitly labeled proxy. Ambiguous matches require clarification. Weather summaries and rain labels are derived from provider data under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Review [usage terms](https://open-meteo.com/en/terms) before commercial use.
- All line items cover the group. The per-traveler figure divides included costs equally. Food, activities, local transport and buffer are estimates computed in Python. Intercity and airport transfers are separate from daily local transport. Missing prices do not represent free travel. Partial budgets omit a within-budget verdict. Saved prices are snapshots, not availability guarantees. Revisions and approvals reuse the checkpoint.
- Identical simultaneous requests share a cache fill. The bounded 128-entry cache resets with the MCP process. PostgreSQL quotas survive restart. A travel provider HTTP 429 starts a cooldown. Unavailable search results distinguish that cooldown from a ThinkAway request limit. Model cooldowns depend on a usable Retry-After header. Exhausted quotas never substitute simulated prices. Set spending controls at the provider as well. An authenticated plan can involve multiple searches. No booking or payment is made.

After sourcing the local helper, run `DATABASE_URL="$TEST_DATABASE_URL" python -m pytest -q tests/test_live_providers.py` for offline fixtures. For a live smoke check, use a future four-day Delhi to Mumbai trip for two adults. Check party prices, hotel totals, timestamps, weather labels, revisions and the exported PDF. This consumes provider quota.

## API and recovery

All mutations require the X-ThinkAway header with value 1. Browser requests must be same-origin. Use the React client for cookie handling. The API rejects cross-site fetch metadata, mismatched origins and unapproved requests without allowing cross-origin credentials. JSON request bodies are limited to 32 KiB. For authenticated integrations use the same cookie jar throughout.

| Method | Path | Behavior |
|---|---|---|
| GET | /health | Checks MCP and PostgreSQL. Startup fails if database setup fails. |
| POST | /api/register, /api/login | Submit email and password, plus name for registration. Issues a rotating HttpOnly session cookie. |
| GET | /api/session | Current account or null, demo and keyless flags. |
| PATCH | /api/account | Update name. |
| PATCH | /api/account/password | Verify `current_password` and set `new_password` using the registration rules. Signs out other sessions. |
| POST | /api/logout | Invalidate session and clear cookie. |
| POST | /api/plan | Submit query of 1–2000 characters. For location clarification send the short answer with the same thread_id. The server restores the request before checking the combined message. |
| POST | /api/resume | Submit thread_id, approve or revise action, and feedback for revisions. Echo ETag in If-Match for duplicate protection. |
| GET | /api/state/{thread_id} | Restore an owned plan from the checkpoint. |
| GET | /api/trips | Current user’s trip summaries in creation order, newest first. |
| DELETE | /api/trips/{thread_id} | Permanently remove ownership and listing after UI confirmation. LangGraph records are retained. |

Responses extend the original plan fields with options, daily weather, revision metadata, version and actual agent statuses. Loading indicates a pending request. There is no simulated live execution. An unavailable cost source is listed as missing. Treat partial estimates accordingly.

Migrations run in version order under a transaction advisory lock. ta_migrations tracks applied files. ta_users, ta_sessions and ta_attempts are separate from ta_trips, which stores only owner, thread UUID, summary fields and timestamps. The saver retains graph outputs. No legacy anonymous record is automatically claimable. Back up the database before rollout.

## LangSmith observability

Set `LANGSMITH_API_KEY` privately in the backend .env, select `LANGSMITH_PROJECT=ThinkAway` and set `LANGSMITH_TRACING=true`. Use a key with write and read access to the intended workspace. The SDK uses its default US endpoint unless you configure LANGSMITH_ENDPOINT for your workspace. Restart FastAPI after changes. To opt out, set LANGSMITH_TRACING=false and restart. A missing key also disables export.

ThinkAway reads the opt-in flag at startup and turns off implicit framework tracing. The explicit LangSmith SDK exporter emits measured graph and agent spans, MCP tool calls and model attempts. Look for trip_plan, trip_clarify, revision_guardrail, trip_revise and trip_approve. Expand child spans for durations, selected routes, retry flags, generic failures and token counts when returned by the model. A review interrupt is marked awaiting_approval. Each invocation uses a new trace ID. No workflow thread ID, account details, query, feedback, tool payload, exception text or model output is needed. Exports are asynchronous and best effort. More than 16 concurrent pending batches can cause dropped telemetry.

Verify with a synthetic request from an activated backend environment. This uses real Groq quota, local MCP, simulated travel data and in-memory checkpoints.

```bash
LANGSMITH_TRACING=true LANGSMITH_PROJECT=ThinkAway LLM_PROVIDER=groq USE_MOCK_DATA=true MCP_TRANSPORT=stdio python -m scripts.verify_groq
```

Only the final hosted readback confirmation verifies receipt. HTTP 403 requires checking the workspace, API key permissions and region. Do not share the key or logs containing secrets.

## Security and reliability review · 22 December 2026

**Release posture.** Use a restricted portfolio demo until the password policy and retention decisions below have been reviewed. No Critical finding was confirmed in the reviewed scope. The review covered the local repository and its Git objects, the built UI, local PostgreSQL and non-destructive Neon checks. It does not certify a running public deployment.

| Severity | Finding | Action and remaining exposure |
|---|---|---|
| High | Login verification could complete after a password change and issue a session using the old hash. The initiating session also survived a password change unchanged. | Fixed. Recheck the verified hash under a PostgreSQL row lock, revoke all old sessions and issue a fresh token transactionally. Registration and first session creation now commit together. |
| High | The approved 6–12 character policy limits single-factor password strength. | Open by design. No policy changes. [NIST SP 800-63B](https://pages.nist.gov/800-63-4/sp800-63b.html) calls for at least 15 characters for single-factor passwords and recommends supporting at least 64. Obtain approval before changing validation. The 128-character legacy login ceiling remains. |
| High | A test run without an explicit database could inherit a developer's database through dotenv. | Fixed. Both runners disable dotenv and require an explicit local test target. Do not run regression fixtures against hosted data. |
| Medium | Revision feedback, previous drafts and provider text entered a privileged model prompt. | Moved to the data message. Normalize common instruction overrides, compare generated tool arguments for flight, hotel and weather, and execute server-constructed arguments only. Prompt classification cannot guarantee model behavior. |
| Medium | Saved-trip removal revokes access but historical checkpoints, raw trip descriptions and related diagnostics can persist. | Open. UI confirmation discloses retention. Restrict database and backup access. Agree on retention periods, deletion and account erasure before collecting public user data. Do not submit personal documents or secrets. |
| Medium | Failed requests could leave handoff text in browser storage. Errors outside the planner could produce sensitive diagnostics. | Consume the prompt on handoff, clear it at sign-out, reject recognizable credentials before checkpointing and return a generic service error with only the exception class logged. Detection cannot recognize every secret. |
| Medium | The health check omitted the application pool, and HTTPS deployments could load external documentation scripts on the session origin. | Health now checks the quota table, MCP session and checkpoint connection. Secure-cookie mode adds HSTS and disables interactive docs. The schema remains at /openapi.json. Docker defaults to secure cookies. Render rejects explicitly insecure cookie configuration. |
| Medium | Public registration allows new accounts without email verification. Registration conflicts can reveal prior use of an email. | Open. Keep a gateway access restriction and enforce trusted proxy boundaries, per-IP limits and provider-side spending caps. The current cookie session lifetime is seven days. |
| Low | CI exposed its trust-authenticated test database on all interfaces, and sensitive backup patterns were incomplete. | CI binds PostgreSQL to loopback and disables checkout credential persistence. Added Git and Docker exclusions for private key formats, logs and local credentials. |

**Verified controls.** The regression suite exercised Argon2id, authentication failures and expiry, concurrent password rotation, cookie attributes, CSRF and denied CORS preflight, ownership checks, SQL parameter handling, sanitized Markdown, guardrails, retries, quotas, approval and saved-state restoration. LangSmith payload checks used a mocked network boundary. Trace content and raw error details were excluded. The local secret scan found no confirmed credential in Git history, Git-visible files or the production bundle. Searches are heuristic. The environment files remained private. Dependency scans found no known advisories in the installed Python set or either npm lockfile at audit time. Repeat scans when resolving fresh transitive versions.

**Neon.** Applied additive migration 003 through the application migration runner. Confirmed one migration record and its active-workflow index, repeat startup, TLS verification, quota denial and usage reconciliation on direct and pooled connections. Synthetic quota transactions were rolled back and checked for absence. No user, trip or historical checkpoint was removed. Startup checks used demo reasoning and mock travel tools. No new hosted model, travel or LangSmith test was conducted. Docker image execution, OS package scanning, Render ingress, live proxy trust and backup recovery remain unverified.

### Public demo provider activation

**Pending approval.** Keep `LLM_PROVIDER=demo`, `USE_MOCK_DATA=true` and `LANGSMITH_TRACING=false` until the owner verifies remaining free allowances, terms and overage settings and privately configures the credentials. Never store a future live switch with Save only. A subsequent deployment could activate it.

1. Open the existing ThinkAway web service in Render → Environment. Keep the existing private Neon pair, `THINKAWAY_DB=neon`, `LOW_MEMORY_MODE=true`, `COOKIE_SECURE=true` and `MCP_TRANSPORT=stdio`. Keep the Free plan and one instance. Do not create another service.
2. If Blueprint-managed, verify the linked revision uses `sync: false` for the three switches and both Neon values. Review its proposed changes before syncing. [Render ignores these entries on updates](https://render.com/docs/blueprint-spec). Keep Blueprint Auto Sync and service auto-deploys off. For a manually created service edit its environment directly.
3. Check the account dashboards and confirm non-commercial eligibility for [Open-Meteo](https://open-meteo.com/en/pricing). Its free endpoints need no key. Travel mode enables weather, geocoding, Google Flights and Google Hotels together. Set provider-side hard usage limits where available. If charges cannot be ruled out, leave the affected integration off.
4. Copy only `GROQ_API_KEY`, `SERPAPI_KEY` and `LANGSMITH_API_KEY` from the private backend configuration into matching Render secret fields. Never import the whole dotenv file. Leave OpenAI credentials unset. Keep the three switches in demo mode until activation is approved.
5. After approval, set the limits first, then use the following values in the dashboard. Use **Save and deploy** to apply each stage. Verify a short synthetic plan after each change. Enable Groq first with simulated prices, then live travel, then tracing. Both the query and revisions may reach the selected model provider.

~~~dotenv
LLM_PROVIDER=groq
MODEL_NAME=openai/gpt-oss-20b
USE_MOCK_DATA=false
LANGSMITH_TRACING=true
LANGSMITH_ENDPOINT=https://aws.api.smith.langchain.com
LANGSMITH_PROJECT=ThinkAway
~~~

**Proposed starting ceilings only.** These are application limits, not confirmed entitlements. Reduce them to fit remaining free balances after allowing for usage by other clients. Do not raise a stricter existing limit. Keep existing login and registration protections.

~~~dotenv
PLANS_PER_10_MIN=6
LIVE_PLANS_PER_10_MIN=6
PLANS_PER_DAY=8
MAX_CONCURRENT_WORKFLOWS=1
MAX_WORKFLOW_TOKENS=32000
GROQ_PER_DAY=24
GROQ_PER_MONTH=300
SERPAPI_PER_MINUTE=4
SERPAPI_PER_DAY=4
SERPAPI_PER_MONTH=30
OPEN_METEO_PER_MINUTE=8
OPEN_METEO_PER_DAY=24
OPEN_METEO_PER_MONTH=240
OPENAI_PER_DAY=0
OPENAI_PER_MONTH=0
SEARCH_CACHE_SECONDS=300
~~~

A full plan plus a revision and approval previously used about nine model calls. Airport lookups and retries can also consume scarce search capacity. These caps prioritize a small public trial and may interrupt planning. Multiple accounts can deplete the shared pool. Groq RPM, TPM and daily token limits are separate from the per-thread token ceiling. UTC app counters do not necessarily match provider billing windows. Check [Groq](https://console.groq.com/docs/rate-limits) and [SerpApi](https://serpapi.com/pricing) directly.

There is no app-level monthly trace cap. Start with at most 250 base traces per month and no extended retention in a dedicated [LangSmith workspace](https://docs.langchain.com/langsmith/usage-and-billing) if supported within the confirmed balance. Leave tracing off if a zero-cost boundary cannot be ensured. Do not change shared workspace limits without checking other projects.

Check HTTPS health, session flags, flight and hotel price sources, weather labels, revision without new searches, approval, PDF and hosted trace readback. Health alone does not verify providers. To roll back, restore the three initial switches together and redeploy. Remove unused provider credentials after disabling them.
