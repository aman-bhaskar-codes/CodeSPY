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

1. Settings: a complete environment gives defaults; a bad key, a missing image, a relative path, an unknown model, a retention under two days or a non-numeric limit is refused with a message that never quotes a secret; Gemini needs both the key and the opt-in; secrets are absent from reprs (`tests/agent/journey/test_runtime.py`).
2. Snapshot files: the real files of an admitted snapshot come back verified; bytes that do not match what was admitted are refused; another organisation's snapshot is not readable; the base-files port gives hashes and bytes (`test_admitted_snapshot.py`).
3. A session composed by the runtime reads a real file of the admitted snapshot through the loop.

## Limits

- This is the composition of the agent only. There is no production API entrypoint yet: it needs the owner's choices for sign-in (GitHub App), object storage and the source reader's deployment.
- The loop still runs in the API process through the local scheduler; no job queue or separate worker exists.
- Docker is the only sandbox; the hosted tier is separate.
- The runtime was tested with the fake sandbox and a stand-in reader; the Docker sandbox over a real archive has not been run together here.
