# Production entrypoint (Track P, step P1)

Status 2026-12-10. Local commit only; no AWS calls were made.

## What exists
- `backend/app/settings.py`: `ServiceSettings`, read from `CODESPY_*`. A hosted deployment fails at startup, naming the setting, unless it has an https origin, `github_app` auth, a cursor key of at least 32 base64-decoded bytes, the `s3` object store with bucket and region, and rate limiting on.
- `backend/app/main.py`: `create_app_from_env()` (run as `uvicorn --factory app.main:create_app_from_env`) builds the database engine from `DATABASE_URL` or `POSTGRES_*`, the session factory, a readiness probe (`SELECT 1`), the object store and the ports, then calls the existing `create_app`.
- `ApplicationPorts.cursor_secret`: the main API cursor codec uses a key shared by every replica instead of a fresh per-process one.
- `infra/api/Dockerfile`: hash-locked install, non-root user, health check that sends the origin's Host header (the API refuses other hosts). Requirements come from `uv export` (the command is in the file).
- Tests: `backend/tests/unit/test_service_settings.py` (14).

## Not done, and why
- **Not built or run:** the Docker image was not built (it needs a base-image download) and no container was started.
- **S3 and SQS:** the object store accepts only `local`; `s3` stops with an error. The AWS adapters still refuse anything but the owned test emulator on purpose, so a hosted deployment cannot start yet. That is step P2.
- **Authentication:** `github_app` is refused by the entrypoint; the OAuth service is not wired from settings. Needs the GitHub App's id, secret and callback, which are the owner's.
- **Worker:** there is no worker entrypoint or Dockerfile; it needs the queue adapter from P2.
- **Other services' cursors:** findings, investigation and triage services still draw their own per-process keys when created elsewhere; only the main codec is shared.
- **Logging, request ids, rate-limit tuning, retention wiring and audit events** are P3; supply-chain checks are P4; the end-to-end executor test is P5.
