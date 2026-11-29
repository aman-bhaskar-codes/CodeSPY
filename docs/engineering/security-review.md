# Security baseline review

Reviewed 2026-11-29 against the code at the commit that adds this file. It covers the HTTP API, the terminal
WebSocket, the agent runtime, the SQL, process and model-call sites, and the upload and workspace paths. It does
not replace a penetration test, and several items below are marked unverified on purpose.

## Method

`scripts/security_inventory.py` lists what the backend exposes and touches: 121 routes with their capability and
mutation guard, 78 fixed SQL statements and the 6 built from anything else, 14 process sites, 8 model-call sites and
the modules that touch files. `--check` fails when a route, a process site, a model call, a file-access module or a
non-fixed SQL statement appears that the reviewed baseline (`backend/tests/security/inventory_baseline.json`) does
not contain, or when a non-fixed SQL statement has no written verdict. The check runs in the security tests.

## What was checked and the result

| Area | Result |
|---|---|
| Authentication on every route | Confirmed: a route is public only if it is on the known list of ten (health, API description, sign-in start and callback, signed webhook, session probe); the capability matrix (SEC-1) declares the rest and a test fails on an undeclared route |
| CSRF and origin | Confirmed: one middleware demands a session, a matching `Origin` (or `Referer`) and a constant-time CSRF token on every mutation except the webhook, which is authenticated by its signature; the CORS list is the one origin |
| Terminal WebSocket | Confirmed: the handshake `Origin` must equal the application origin, the session cookie and the session's owner are checked before the shell opens, input and control frames are size-capped. Limit is two terminals per session and four per person (see S-7) |
| Event streams | Confirmed: the stream routes resolve the same tenant context as the REST routes and answer 404 before any byte is sent |
| Idempotency for creates | Confirmed: every route that creates a resource requires `Idempotency-Key`; the routes without it are cancellations, searches, previews and decisions (see S-8) |
| Input size and validation | Confirmed: JSON bodies go through one reader with a 64 KiB default cap and strict contracts; uploads are streamed with the archive limits; client paths go through `normalize_workspace_path` and the archive path rules; sensitive paths are refused on write |
| SQL | The 78 fixed statements are bound by parameters. The 6 built from anything else were each reviewed (see below); none takes client input |
| Processes | Ten modules, all reviewed in SEC-2; only the sandbox adapters run uploaded code |
| Models | Agent file, command and tool output is redacted before it reaches a model; investigation context goes through the privacy transform; the Gemini agent refuses to start without `CODESPY_LIVE_GEMINI=1` and a key |
| Error bodies | Confirmed: errors are a code and a generic message with a request id; the app does not run in debug mode |
| Cross-tenant access | No finding in the route layer: every handler resolves membership and repository grant in the database, and the existing cross-tenant tests pass. "Every query carries the tenant filter" is **unverified** (S-9) |

### The six statements built from something other than a fixed string

| Where | Why it is safe |
|---|---|
| `accounting_repository.py` `statements[name]` | a dictionary of four fixed statements, looked up by a name the code picks |
| `agent/control.py` (two) | the only value is an integer made by `int()` from a constructor argument |
| `embed_job.py` loop variable | runs over a tuple of fixed statements |
| `publication.py` statement timeout and idle timeout | integers from settings, range-checked in the constructor; now also converted with `int()` (hardening made in this review) |

## Findings

No critical and no high finding is open. The medium findings S-1 and S-3 to S-6 are fixed and S-9 is partly fixed; of the low findings S-2, S-8, S-10 and S-12 are fixed or verified, and S-7 and S-11 are accepted with their reasons (see the table).

| # | Severity | Finding | Status |
|---|---|---|---|
| S-1 | Medium | The API description and its interactive pages (`/docs`, `/redoc`, `/openapi.json`) were served in every environment | **Fixed**: a hosted API serves none; tested |
| S-2 | Low | The statement and idle timeouts in `SET LOCAL` were formatted from values only range-checked | **Fixed**: converted with `int()` |
| S-3 | Medium | No HTTP rate limit outside the agent's own limits (sign-in, upload, import and search routes can be called without a bound) | **Fixed** (per-process): token buckets by route class (sign-in 20 a minute by address; uploads, imports and analyses 30 a minute and searches 120 by session; other writes and reads higher), 429 with `Retry-After`, health and the webhook exempt. Not shared between API processes: a limiter in front of the service is still needed for volume |
| S-4 | Medium | The audit trail covers the agent and the kill switch only; repository creation and binding, imports, triage, memory review and usage reads leave no audit entry | **Fixed** for creation, binding, GitHub requests and imports, upload reservation, deletion, triage and memory recording and review: one entry per successful action, with ids and status and no request content, in the chained trail. Written just after the action, so an audit outage is logged and does not block the request. Reads (usage) are not audited |
| S-5 | Medium | The API sets no security headers (HSTS, referrer policy, frame protection); only `nosniff` on one route | **Fixed**: every API response (refusals included) carries `nosniff`, `no-referrer`, `DENY`, same-origin resource policy and a locked-down permissions policy; `/api` and `/health` also get `default-src 'none'; frame-ancestors 'none'` and `no-store`; HTTPS deployments add HSTS. The web tier still sets the page's own policy |
| S-6 | Medium | Gemini can be selected in any environment if `CODESPY_LIVE_GEMINI=1` is set; ADR 0008 and the owner decision say Gemini is for owner testing only | **Fixed**: the runtime refuses to start with Gemini when `CODESPY_ENVIRONMENT=hosted`. The hosted deployment must set that variable (a HB-3 item) |
| S-7 | Low | Terminals: two per session and four per person; the plan said one per session per person | **Accepted**: a workbench with VS Code's terminal panel needs more than one shell, each shell lives in the same no-network, resource-limited sandbox, ends after its lifetime or idle limit, and is counted by the terminal rate limit. The constants stay (`MAX_TERMINALS_PER_SESSION`, `MAX_TERMINALS_PER_PRINCIPAL`) and the plan's "one" is withdrawn |
| S-8 | Low | `review_memory`, `prepare_architecture_report` and the agent approval and patch decisions have no idempotency key | **Verified safe, with tests**: a memory review carries a `request_key` in its body and replays by receipt; a report's preparation only creates shards that have not started, under fixed shard keys; an approval or patch answered twice is refused under a row lock and runs once (`test_double_submit.py`) |
| S-9 | Medium | "Every query has the tenant filter" is not checked mechanically | **Partly fixed**: a source scan finds every select, update and delete on a table with an `org_id` and requires its statement to name the organisation or have a written review. 489 statements: 470 name it, 19 were reviewed (5 false positives through scope helpers, 5 fenced or principal-wide, 6 maintenance jobs, 3 follow-ups). It is a pattern check, not a proof; row-level security would be the stronger guarantee |
| S-10 | Low | The CSRF cookie is not `HttpOnly` although the token is also in the `/session` body | **Fixed**: the cookie is `HttpOnly` (the frontend takes the token from the response body and never read the cookie); tested |
| S-11 | Low | The person's own message text reaches the model unredacted (only file, command and tool output are redacted) | **Accepted by design**: it is the person's own instruction to a model they chose to use; redacting it would change what they asked. Anything the agent reads from files, commands and tools is still redacted before it reaches the model |
| S-12 | Low | `logger.exception` records tracebacks; whether any exception message can carry file content is not verified | **Fixed and enforced**: a log line now names an exception's type and place (`app/logging_safe.py`), never its message; the tool and retention paths, the investigation tools and the audit writer were changed, and an error reply to the model no longer quotes an internal exception. A test scans the source and fails on any log call that prints an exception, its message or a traceback |

## Limits of this review

- The review read the route layer, the middleware, the terminal and the inventory output, and ran the existing tests.
  It did not trace every service for tenant filters (S-9) or fuzz the endpoints.
- Frontend, infrastructure, IAM and the web tier are out of scope (INF-0, HB-3).
- The inventory finds patterns, not intent: a call it cannot see (a computed name, a library that wraps process or
  database access) is not in it.
