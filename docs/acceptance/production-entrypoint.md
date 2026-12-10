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

## Worker entrypoint (after P3)
- `python -m app.worker_main` (`backend/app/worker_main.py`, image `infra/worker/Dockerfile`, same hashed-requirements recipe as the API with `infra/worker/requirements.txt`): builds the queue consumer, outbox dispatcher, recovery, cleanup and, now, **event retention** (`RetentionWorker`, run with memory maintenance) from the environment; stops cleanly on SIGTERM or SIGINT and disposes the engine. Use a separate database role for it in `DATABASE_URL`.
- New settings: `CODESPY_ADMISSION_IMAGE` (required, a pinned `sha256:` image ID; startup fails without it) and `CODESPY_SANDBOX_ROOT`.
- Tested (`tests/unit/test_worker_main.py`, 2): refuses without the image; composes with injected ports and stops on the event. Not tested: a real consumer loop against SQS or PostgreSQL, signal handling in a real process, the image build.
- **Not composed here, so those jobs are not run:** structural analysis, scans, indexing, embeddings and investigations (they need the analysis images and a model runtime with budgets, keys and qualified models). The worker logs this at startup. The admission sandbox shells out to `docker`, so the image needs the CLI and a daemon or socket; that is a deployment choice (a stronger sandbox tier is already an owner-together item), so the Dockerfile only notes it.
- Request ids still do not reach the worker or job events.

## Not done, and why
- **Not built or run:** the Docker image was not built (it needs a base-image download) and no container was started.
- **Real AWS:** nothing has been exercised against a real bucket or queue; bucket and queue creation, IAM roles, KMS and lifecycle are the owner's.
- **Authentication:** `github_app` is refused by the entrypoint; the OAuth service is not wired from settings. Needs the GitHub App's id, secret and callback, which are the owner's.
- **Worker:** there is no worker entrypoint or Dockerfile; it needs the queue adapter from P2.
- **Other services' cursors:** findings, investigation and triage services still draw their own per-process keys when created elsewhere; only the main codec is shared.
- **Logging, request ids, rate-limit tuning, retention wiring and audit events** are P3; supply-chain checks are P4; the end-to-end executor test is P5.
