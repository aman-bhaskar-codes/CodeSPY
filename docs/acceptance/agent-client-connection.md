# Acceptance: the agent client and the server

Scope: how the agent panel talks to the server (routes, errors, expiry, starting a session) and what still stands between
the panel and a running backend. The panel itself is in [the agent panel](agent-panel.md).

## What exists

| Part                                                                                    | Where                                                    |
| --------------------------------------------------------------------------------------- | -------------------------------------------------------- |
| One description of a failed request: message, wait, fatal or stale                      | `frontend/src/features/agent/errors.ts`                  |
| `Retry-After` read from a 429 and kept on the error                                     | `frontend/src/api/client.ts` (`ApiError.retryAfter`)     |
| A connection that stops, with a reason, on 401, 403 or 404 and retries on anything else | `features/agent/state/sessionConnection.ts`              |
| Conversation data cleared on sign-out, lost access or a change of user                  | `agentSessionStore.ts`, `workspace/SessionBoundary.tsx`  |
| Session start from an open snapshot, with the created id checked                        | `features/agent/slots.tsx`, `commands.ts`                |
| Reload after a 409                                                                      | `features/agent/slots.tsx`, `state/sessionConnection.ts` |

## Behaviour

- **401** is reported once by the shared request code, which clears the workspace; the agent's conversation is cleared with
  it, and a signed-out stream is closed and not retried.
- **403 and 404** close the connection with "You do not have access to this session." or "This session no longer exists.";
  the message box is closed, the status bar says Unavailable, and no stream is opened (browser test).
- **409** means the agent moved on: the panel reloads the stored events and says so.
- **429** holds the message box for the seconds the server asked, keeps the typed text, and opens it again (browser test).
- **Network failures** keep retrying with a growing delay, and the panel shows "Reconnecting… (last event N)".
- **Approvals:** applying every hunk and rejecting a patch go through the approval route the server already serves (browser
  test checks that no patch route is called); only a partial apply uses the patch route.
- **Starting a session:** the panel offers "Start agent session" when a snapshot is open and puts the new session's id in the
  address; a response without a real session id is refused.

## Checks

236 unit tests and 38 browser tests pass (typecheck, lint and build clean). The first bundle is 526.28 kB (153.23 kB gzip);
the agent's code is a separate 66 kB gzip chunk loaded on demand.

## Server side of the connection

Built for this step (migration `0053_patch_selection`, `agent/local_runtime.py`, the patches route):

- **Applying part of a patch.** `POST /agent-sessions/{id}/patches/{patchId}` with `{decision, hunks}` answers the patch's
  approval. The chosen hunks are stored with the answer (`agent_approvals.hunks_json`, only for a patch); the loop builds the
  plan for those hunks against the files as they are, keeps it in the journal so a restart applies the same thing, applies
  it under a request digest that differs from the whole patch's, and tells the model which hunks were left out.
  `diff.decided` says `partially_applied` with the hunks applied. A choice that names no hunk of the patch, or files that
  changed since the proposal, changes nothing and is reported to the model as invalid.
- **Hunk ids are unique within a patch** (`h1`, `h2`, ... across files); they used to restart in every file.
- **A runnable local agent** (`CODESPY_AGENT_LOCAL=scripted` on `scripts/phase2_local.py`): a rule-based stand-in for the
  model over a demo workspace and the in-memory sandbox, whose tests fail until the demo's off-by-one is fixed in the files.
  It makes the commands, the loop, the journal, approvals and the stream reachable from a browser without a model provider
  or a container runtime. Not for a deployed API.
- **Connected browser test** `frontend/tests/e2e/agent-connected.spec.ts`: skipped unless `CODESPY_E2E_REPOSITORY`,
  `CODESPY_E2E_SNAPSHOT` and `CODESPY_E2E_AGENT=scripted` are set, like the existing connected test.

## Verified

- **Backend:** lint, format and types are clean, and the whole agent suite passes against PostgreSQL and real containers: the
  migration, the stored selection, the loop's partial apply, the patches route, a whole session through the local wiring.
- **Connected browser test:** `frontend/tests/e2e/agent-connected.spec.ts` passes against the real API and PostgreSQL. It
  starts a session from an open snapshot, answers a patch of three hunks with two of them, approves a failing test run, applies
  the last hunk, approves the passing run, and reloads to find the same conversation on the server. The API log shows no errors.

- **Connected controls test:** `frontend/tests/e2e/agent-connected-controls.spec.ts` also passes against the real API: a plan-mode
  session shows no edit controls until the plan is approved, then the server switches it to act mode and the same turn goes on
  to propose the patch; a checkpoint is compared and restored for files and conversation, the stored events include
  `checkpoint.restored`, and the sessions list shows the sessions newest first and reopens one.

Run them with the agent-only server, which needs only the owned PostgreSQL (no emulator, queues or admission image):

```
cd backend && uv run python ../scripts/agent_local.py --env-file <owned env file> --ids-out ids.env   # serves on 127.0.0.1:8000
npm --prefix frontend run dev                                                                          # proxies /api to 8000
cd frontend && export $(cat ../backend/ids.env) && CODESPY_E2E_AGENT=scripted npx playwright test tests/e2e/agent-connected.spec.ts
```

The server migrates a fresh database to the current head, seeds one sealed demo snapshot (the explorer tree is empty for it; the
agent works on its demo workspace whatever the snapshot is), and drops the database when it stops.

The job queue still does not start the loop: the local scheduler runs it inside the API process.
