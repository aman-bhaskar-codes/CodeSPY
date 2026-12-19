# Acceptance: the agent over real repositories

## What exists

| Part                                                                                          | Where                                              |
| --------------------------------------------------------------------------------------------- | -------------------------------------------------- |
| `AdmittedSnapshotFiles`: the files of a sealed snapshot through the verified source reader (size and hash checked, re-checked afterwards; secrets and files over 2 MiB left out) and `AdmittedBaseFiles` for the git tools | `backend/app/services/agent/snapshot_files.py`     |
| `AgentRuntimeSettings.from_env` and `build_agent_runtime`: real snapshots, the Docker sandbox, the chosen model, audit trail, kill switches, rate limits, spending cap and retention, over separate API and worker database roles | `backend/app/services/agent/runtime.py`            |

## Environment

| Variable                                   | Meaning                                                       |
| ------------------------------------------ | ------------------------------------------------------------- |
| `AGENT_EVENT_KEY`                          | 32 random bytes, base64: protects events and the journal       |
| `AGENT_SANDBOX_IMAGE`, `AGENT_SANDBOX_ROOT` | The sandbox image and an absolute directory for workspaces     |
| `AGENT_MODEL`                              | `gemini` (default) or `scripted`                               |
| `GEMINI_API_KEY`, `CODESPY_LIVE_GEMINI=1`  | The owner's key, and the explicit consent to send code to Google |
| `GEMINI_MODEL_AGENT` / `_FAST` / `_DEEP`   | Optional model names                                           |
| `AGENT_RUNNING_SESSIONS`, `AGENT_DAILY_COST_USD`, `AGENT_RETENTION_DAYS` | Limits (defaults 3, 50, 30)                    |

## Checks

MVP baseline on 2026-12-12 at `09c75a6`: the agent suite against a dedicated PostgreSQL 16 database migrated to
Alembic head completed in 8 minutes 49 seconds, with **692 passed and 155 skipped**.

## API and worker boundary

The command handlers receive workspace, checkpoint, audit, and session services directly. The runner
and the API share cancellation cleanup, and an API cancellation records the request while an active runner
holds the session lease. Cancellation of an idle or parked session uses its own lease identity.

On 2026-12-12, 47 PostgreSQL-backed command, file route, checkpoint, and agent journey checks passed.
Two focused cancellation checks passed after the final lease identity change. MyPy, Ruff, and the reviewed
security inventory passed, and OpenAPI regeneration produced no diff.

## Durable wakeup producer

Migration `0065_agent_wakeups` adds a wakeup record keyed by organization, session and event sequence.
When composed for durable wakeups, message and approval commands insert a wakeup in the same transaction as
their event. An idempotent message replay keeps one wakeup. Two PostgreSQL tests verified message deduplication,
approval wakeups, and rollback of both commands when recording a wakeup fails.

## Local agent worker

Migration `0066_agent_wakeup_delivery` adds acknowledgement timestamps and grants the worker role delivery access.
Each worker locks the oldest pending wakeup for a session. It checks the current membership, invokes the
existing runner, and acknowledges the wakeup after the runner returns. A busy runner or lost lease leaves the
wakeup pending. Cancellation before acknowledgement releases the claim and leaves the wakeup available on restart.

For a local integration, compose the API's agent routes with a runtime built using `AGENT_DURABLE_WAKEUPS=1`.
Start the consumer separately with `PYTHONPATH=backend python -m app.agent_worker_main`. Both processes need the
same agent event key, workspace root, and database. The worker uses its own database role, at least two available
connections, the local object store, and the pinned source-reader and per-command sandbox images. Set
`AGENT_MODEL=scripted` for a local run without a model provider.

The focused PostgreSQL suite passed five tests. It exercised message and approval delivery, rollback on producer
failure, and cancellation after the runner returned but before acknowledgement. A competing worker skipped the
locked wakeup. Retrying it completed acknowledgement without a second model call. A separate case left a simulated
dead worker's lease in the database, verified that a ready session could run first, then advanced the lease expiry
and verified that the pending wakeup was picked up.

The local worker also checks for stalled sessions about every 30 seconds between deliveries. A session must have
been running without updates for at least five minutes, have no live lease, have an authorized owner and have durable
wakeup history with no pending wakeup. The sweep reopens its last handled wakeup. The test verified that two sweeps
could reopen it only once and that recovery reused the prior model response. The split-process HTTP smoke test passed
again with recovery enabled.

### Split-process local smoke test

The loopback fixture API can launch a separate scripted worker against its owned PostgreSQL test database
and a shared Docker sandbox workspace:

```sh
python scripts/agent_local.py --env-file <owned-test-env> --worker-image <local-sandbox-image-id> --ids-out <fixture-ids-file>
```

The API uses the API role for command writes, while its child consumes wakeups with the broker role. A smoke test
on 2026-12-12 created a session over HTTP, submitted a message, approved the worker's proposed patch, and read
the patched file back through the API. The worker then requested approval for the test command.
The test stopped at that approval. It used the built-in demo snapshot and an existing local Docker image.

The standard API entry point still needs an authenticated agent composition for deployment. Delivery holds one
database connection during each turn. The local sweep covers sessions with existing durable wakeup history.

### Run lease fencing

Each runner invocation acquires a unique lease identity. Journal and event writes lock and verify the current
lease before publishing. Agent patches verify and hold that lease while applying the file changes. A runner with
an expired or replaced lease returns `lease_lost`, leaving the wakeup pending and preserving the successor's lease.

On 2026-12-12, 55 PostgreSQL journey checks passed with journal and event fencing. The final targeted run
passed both stale-runner cases. One replaced the lease before a model receipt was written. The other expired
the lease after the tool-start event and verified the approved patch left the file intact. The split-process
HTTP smoke test passed with all guards enabled.

The runner renews its lease during long effects. If renewal reports a lost lease, it cancels the running task,
closes the command stream, and leaves the wakeup pending. Closing a Docker command stream invokes the adapter's
existing container cleanup. Four focused PostgreSQL checks passed, including lease loss during a blocked fake
sandbox command, and the local split-process HTTP smoke test passed again.

Two opt-in Docker journey tests passed against PostgreSQL and the local arm64 sandbox image. The lease-loss
test waited for a real command container to start, transferred the lease, and verified that the worker stopped
the container. The wakeup stayed pending and no tool receipt was written.
Durable sandbox coordination across hosts still needs end-to-end verification.

### Local-only model

Run Ollama with `OLLAMA_NO_CLOUD=1` bound to `127.0.0.1:11434`. Set `AGENT_LOCAL_ONLY=1` and
`OLLAMA_MODEL` to an installed model such as `qwen3:4b`. The profile selects Ollama by default and
refuses Gemini even if Gemini credentials and its live opt-in are present. Ollama requests use only
the fixed loopback address, skip environment proxies, and refuse redirects. If Ollama is unavailable,
the turn reports an unavailable model. CodeSPY sends no fallback request.

The installed `qwen3:4b` model completed a synthetic tool-call and tool-result round trip over loopback
with Ollama cloud features disabled. The adapter sends non-streaming requests and delivers the reply
after generation. The full repository Improve workflow with this model remains unverified.

The focused model and runtime tests reported 13 passed and one database-backed test skipped.
See the [Ollama local-only configuration](https://docs.ollama.com/faq#how-do-i-disable-ollamas-cloud-features).

### Gemini Improve integration

The Docker journey suite passed three tests, including an Improve run on the disposable repository through
the HTTP API, durable worker, and real Docker sandbox. The Gemini adapter used a test transport and synthetic
key. The test verified a source read, patch approval before the edit, command approval before execution,
Gemini tool responses and signature replay, the persisted edit, and `IMPROVE_OK` from the sandbox.
Live Gemini response quality and account behavior were outside this run.


1. Settings: a complete environment gives defaults; a bad key, a missing image, a relative path, an unknown model, a retention under two days or a non-numeric limit is refused with a message that never quotes a secret; Gemini needs both the key and the opt-in; secrets are absent from reprs (`tests/agent/journey/test_runtime.py`).
2. Snapshot files: the real files of an admitted snapshot come back verified; bytes that do not match what was admitted are refused; another organisation's snapshot is not readable; the base-files port gives hashes and bytes (`test_admitted_snapshot.py`).
3. A session composed by the runtime reads a real file of the admitted snapshot through the loop.

## Limits

- This is the composition of the agent only. There is no production API entrypoint yet: it needs the owner's choices for sign-in (GitHub App), object storage and the source reader's deployment.
- The loop still runs in the API process through the local scheduler; no job queue or separate worker exists.
- Docker is the only sandbox; the hosted tier is separate.
- The runtime was tested with the fake sandbox and a stand-in reader; the Docker sandbox over a real archive has not been run together here.
