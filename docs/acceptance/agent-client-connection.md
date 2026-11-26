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

## Not done: running against the real backend

The acceptance test for this step is the backend's scripted vertical slice driven through the browser. It cannot run yet:

1. **The agent loop is only built inside tests.** No application entry point creates the model, the sandbox, the job
   scheduler and the command services, so a running API has no `agent_commands`. A local composition with the scripted model
   and the fake sandbox is needed first.
2. **Applying only some hunks has no server route.** `POST /agent-sessions/{id}/patches/{patchId}` (contract
   `AgentPatchDecisionV1`) is not served, and the loop applies a whole patch. The panel falls back to approve or reject.
3. **A database is required** to run the backend's tests and the connected browser test, and the disposable one cannot start
   until Docker's broken container record is cleared.
