# Acceptance: retention of finished agent sessions

## What exists

| Part                                                                                          | Where                                              |
| --------------------------------------------------------------------------------------------- | -------------------------------------------------- |
| `codespy_purge_agent_sessions(org, cutoff, limit)`: removes finished sessions (completed, failed, cancelled) last changed before the cutoff, with their events, journal, approvals, checkpoints and workspace records | `backend/alembic/versions/0057_agent_retention.py` |
| The guards on those tables allow a DELETE only while the transaction is a purge; every update and every other delete is still refused | same migration                                     |
| Only the worker and operator roles may run the function; no role has DELETE on these tables    | same migration                                     |
| `RetentionService.run_once` (every organisation with something due, 200 sessions at a time) and `run_forever` (hourly); default period 30 days, never under 2 | `backend/app/services/agent/retention.py`          |
| The local API script runs it hourly                                                            | `scripts/agent_local.py`                           |

## Checks (`backend/tests/agent/journey/test_retention.py`)

1. An expired finished session is removed from every table it fills, including its workspace revisions, and the audit trail keeps its entries and still verifies.
2. Idle, running, waiting and interrupted sessions are never removed, however old; a finished session inside its period stays; a shorter period removes it.
3. Purging one organisation leaves another organisation's expired sessions alone.
4. A backlog of 205 sessions is removed in batches.
5. Direct deletes and updates on the session tables still fail; the function refuses a cutoff under a day old and a batch outside 1 to 1,000; only the worker and operator roles can run it, and no role has DELETE on the tables.
6. The migration goes down (the strict guards come back) and up again.

## Limits

- The 30 days is the plan's default for events; the owner's retention periods (O9) are not decided, so it is one setting, `AgentRetention.session_days`.
- The audit trail is never purged: the plan's one year would break the chain from its start, so pruning needs an anchored chain first.
- Sandbox bundles and object-store data are not covered; they belong to the hosted sandbox and storage work.
- A session in the idle state is never removed even if abandoned; closing or ending it is what starts its clock.
- There is no worker process yet to run it in production; the hourly loop is in the local script.
