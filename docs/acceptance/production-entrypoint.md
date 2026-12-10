# Production entrypoint (Track P, steps P1 to P3)

Status 2026-12-10. Local commit only; no AWS calls were made.

## What exists
- `backend/app/settings.py`: `ServiceSettings`, read from `CODESPY_*`. A hosted deployment fails at startup, naming the setting, unless it has an https origin, `github_app` auth, a cursor key of at least 32 base64-decoded bytes, the `s3` object store with bucket and region, and rate limiting on.
- `backend/app/main.py`: `create_app_from_env()` (run as `uvicorn --factory app.main:create_app_from_env`) builds the database engine from `DATABASE_URL` or `POSTGRES_*`, the session factory, a readiness probe (`SELECT 1`), the object store and the ports, then calls the existing `create_app`.
- `ApplicationPorts.cursor_secret`: the main API cursor codec uses a key shared by every replica instead of a fresh per-process one.
- `infra/api/Dockerfile`: hash-locked install, non-root user, health check that sends the origin's Host header (the API refuses other hosts). Requirements come from `uv export` (the command is in the file).
- Tests: `backend/tests/unit/test_service_settings.py` (14).

## P2: AWS-capable adapters
- `S3ObjectStore(..., aws=True)` and `SQSQueue(..., aws=True)` accept Amazon only: the client's endpoint must be `*.amazonaws.com` over https, the bucket name must be valid, and the queue URL must be `https://sqs.<region>.amazonaws.com/<12-digit account>/<name>`. Without `aws=True` the old rule stands (owned loopback emulator only), so a test cannot reach a real bucket.
- `adapters/aws_clients.py` builds clients from the standard credential chain (task or instance role); it takes no keys, and ignores `AWS_ENDPOINT_URL*` overrides.
- `app.main.build_object_store` qualifies an S3 bucket once at startup (versioning enabled, conditional creation supported, stable version ids), so a wrong bucket stops the process before it serves. `build_queue` builds the worker's SQS queue.
- Verified with fake clients in `backend/tests/unit/test_aws_adapters.py` (5): accepts real endpoints, refuses emulator or foreign endpoints and bad names, ignores endpoint overrides, stops startup on an unversioned or non-conditional bucket. The unit, ports and security suites pass (159). **Not run:** the emulator tests (`tests/phase2/emulator`, which need the Docker emulator) and any call to real AWS; no AWS call has been made.

## P3: request ids and structured logs
- `app/observability.py`: `RequestIdMiddleware` (outermost, pure ASGI) returns `X-Request-ID` on every response, echoing a well-formed incoming id (8-64 of `A-Za-z0-9._-`) or generating one, also on refused hosts and unknown routes; CORS exposes the header. One `codespy.access` line per request has method, path (no query string), status and duration.
- `JsonFormatter` / `configure_logging(level)`: JSON lines on stderr with the request id on every line written during the request; exceptions are described by type and place only (`logging_safe.describe`), never their message. `CODESPY_LOG_LEVEL` sets the level; uvicorn's own access log is replaced by the line above.
- Already present, so not rebuilt: per-route-class rate limiting (`api/rate_limit.py`, in-process buckets, so the limit is per replica; a limiter in front is still needed for volume) and the audit log for sensitive actions (`audit_routes.py`).
- Verified by `backend/tests/unit/test_observability.py` (5); unit, ports and security suites pass (164).
- **Not done:** the request id is not yet passed to the worker or into job events, and not every service logs through the JSON formatter with extra fields; metrics hooks are not added; `RetentionWorker` (event retention) is not wired into any process because there is still no worker entrypoint; a retention-period setting and a shared (database or gateway) rate limit are not built.

## Worker entrypoint
- `python -m app.worker_main` (`backend/app/worker_main.py`, image `infra/worker/Dockerfile`, same hashed-requirements recipe as the API with `infra/worker/requirements.txt`): queue consumer, outbox dispatcher, recovery, cleanup and event retention (run with memory maintenance) from the environment; stops cleanly on SIGTERM or SIGINT and disposes the engine. Use a separate database role for it in `DATABASE_URL`.
- `CODESPY_WORKER_OPERATIONS` (comma list, default `admission`): `admission` needs `CODESPY_ADMISSION_IMAGE`; `analysis` needs `CODESPY_ANALYSIS_IMAGE` and `CODESPY_ANALYSIS_TOOLCHAIN_HASH` (64 lowercase hex, not all zeros). `scan`, `index` and anything else are refused by name. Missing settings stop startup naming the setting; the API's own startup is unaffected. `CODESPY_SANDBOX_ROOT` is the parent; each runner uses its own subdirectory (`admission/`, `analysis/`) because a runner claims its directory with an exclusive ownership marker.
- `analysis` composes the structural, AST-facts and binary/bundle-facts dispatcher (`ProfileDispatchOperation`) over `DockerAnalysisRunner`. Before any job is taken, startup qualifies each sandbox image and refuses to start if the analysis image's toolchain label differs from the configured hash.
- Tested: `tests/unit/test_worker_main.py` (settings failures, default admission-only, analysis composition and startup order, toolchain mismatch refusal, clean stop) and, on PostgreSQL 16, `tests/ast_facts/test_worker_composed_analysis.py` (a queued binary-analysis job is dispatched, consumed through the worker's own composition and published; the runner there is the in-process fixture runner).
- **Not done:** no real analysis, scanner or admission container ran (no Docker image was built or started); the SCIP lane is not composed (needs the knowledge-graph service); scans (need runtime manifest, finding catalog, advisory bundle, scanner image, with no production loaders yet), indexing, embeddings and investigations are not composed, and the worker logs that at startup; a real consumer loop against SQS, signal handling in a real process and the image build are untested; request ids do not reach the worker or job events. `scripts/phase2_local.py` calls `qualify_analysis()` on the admission runner, which only the analysis runner has (the admission method is `qualify()`); not changed here.

## Admission policy for uploads
- `CODESPY_ADMISSION_POLICY` (`v1` default, `v2` to `v5`) sets the policy new uploads are checked under; `v5` admits recognised ELF/PE/Mach-O binaries and JS bundles under `dist/` or `build/`. It is per process, not per repository or request, and existing snapshots keep the policy stored with them (the worker resolves any registered policy by digest). Tested: setting default and mapping (`test_service_settings.py`); admission under V5 and the binary pipeline were already covered on PostgreSQL.
- **Not tested or not done:** an HTTP upload of a binary through a running API under v5 (the upload route itself was not exercised with a binary); the admission sandbox image's behaviour on binaries (no image built); a per-repository choice and any UI for it; hosted use of `v5` is a decision for you (50 MiB binaries and hostile executables are accepted as static data only).

## Not done, and why
- **Not built or run:** the Docker image was not built (it needs a base-image download) and no container was started.
- **Real AWS:** nothing has been exercised against a real bucket or queue; bucket and queue creation, IAM roles, KMS and lifecycle are the owner's.
- **Authentication:** `github_app` is refused by the entrypoint; the OAuth service is not wired from settings. Needs the GitHub App's id, secret and callback, which are the owner's.
- **Worker:** there is no worker entrypoint or Dockerfile; it needs the queue adapter from P2.
- **Other services' cursors:** findings, investigation and triage services still draw their own per-process keys when created elsewhere; only the main codec is shared.
- **Logging, request ids, rate-limit tuning, retention wiring and audit events** are P3; supply-chain checks are P4; the end-to-end executor test is P5.
