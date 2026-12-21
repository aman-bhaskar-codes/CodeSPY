# Acceptance: the audit trail and the kill switch

## What exists

| Part                                                                                          | Where                                                  |
| --------------------------------------------------------------------------------------------- | ------------------------------------------------------ |
| `agent_audit_events`: per-organisation hash chain; the database rejects forks, edits and deletes | `backend/alembic/versions/0055_agent_audit.py`         |
| `agent_kill_switches`: one global row and one per organisation                                 | same migration                                         |
| `AuditLog` (append inside the caller's transaction, read, verify) and `KillSwitch`             | `backend/app/services/agent/audit.py`                  |
| Recorded: session created, approval decided (with the rule), terminal opened and closed, switch engaged and released, session stopped by a switch | approvals, sessions, terminal, runner |
| The loop checks the switches before every step and tool call; new messages and terminals are refused while one is engaged (HTTP 503 `kill_switch_engaged`) | `runner.py`, `commands.py`, `terminal.py` |
| Admin routes: `GET /api/v1/orgs/{org}/agent-audit`, `.../agent-audit/verify`, `GET` and `PUT .../agent-kill-switch` (owners and admins only; anyone else gets 404) | `backend/app/api/agent_admin_routes.py` |

## Checks (`tests/agent/journey/test_audit_and_kill.py`)

1. Entries chain from 1 with a zero hash, and `verify` recomputes every hash and link.
2. The database refuses a row that does not continue the chain, and every update and delete. Someone who can switch the triggers off and edit a row is found by `verify`.
3. Entries hold identifiers and short facts only: a message's text and a patch's contents never appear.
4. While a switch is engaged no message starts; releasing it allows one again. A running session stops at its next step with one error event and the status `interrupted` (it can be resumed), without another model call. A global switch stops every organisation; another organisation's switch stops nobody else.
5. Over HTTP: an admin reads and verifies the trail and throws the switch (recorded in the trail); a plain member, and an unknown organisation, get 404.

## Limits

- Only some actions are recorded so far: approvals (including patch decisions), session creation, terminals and the switches. File saves by a person, plan decisions, policy changes and sign-ins are not yet.
- Organisation policy rules and an admin policy API are not built; the session rules and built-in denylist remain.
- The global switch has no route: it is set by an operator through the database role that owns it.
- Retention: the plan keeps the trail for a year; no job deletes anything, and the guard would refuse deleting from it.
- The chain proves order and integrity within the database's own history; it is not anchored outside it.

## Cancel during a model response

The leased worker checks for a persisted Cancel request while awaiting a model response. It closes the stream before finalizing the session and releasing the lease. Interrupt still takes effect at a step boundary. The offline regression uses a stalled stream and checks that cancellation closes it without recording a completed assistant message.

Local tests verified that cancelling a running Docker command removes its command container and journals an unknown outcome. Losing the worker lease also removes the command container. The global kill switch closes an active scripted model response and records the interruption in the audit trail. A live provider run remains unverified.
