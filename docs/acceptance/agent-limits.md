# Acceptance: agent rate limits

## What exists

| Part                                                                                          | Where                                            |
| --------------------------------------------------------------------------------------------- | ------------------------------------------------ |
| Token buckets per organisation, person and kind of command, taken with one statement in PostgreSQL | `backend/app/services/agent/limits.py`, migration `0056_agent_limits.py` |
| Messages: ten a minute; new sessions: ten an hour; terminals: ten, then one a minute          | `AgentLimits` defaults                           |
| At most three sessions running at once per person                                              | `LimitService.check_running`                      |
| A daily cost cap per organisation (USD 50 per UTC day): model charges are added once per model step, the loop stops at its next step when the cap is reached, and new messages are refused until midnight UTC | `agent_daily_spend`, `runner.py`, `commands.py`  |
| Refusals are HTTP 429 with a stable code and `Retry-After`                                     | `app/api/application.py` (`RateLimited`)         |

## Checks (`backend/tests/agent/journey/test_limits.py`)

1. A bucket empties, refuses with the wait, and refills with time; buckets are separate per kind and per person.
2. Twelve simultaneous requests against a bucket of five: exactly five succeed.
3. Messages are limited through the real commands; the running-sessions cap ignores the session's own run.
4. The daily cap stops the loop after the step that crossed it (one error event, session idle), refuses new messages with the time until midnight, and a replayed step does not charge twice.
5. Over HTTP a limit is a 429 with `retryable: true` and a `Retry-After` of at least one second.

## Limits

- The numbers are defaults in code; there is no organisation policy to change them yet, and no per-plan entitlements.
- The spend total counts model charges as the adapter estimates them; a crash between saving a model result and adding it loses that one charge.
- Only commands that start work are limited (messages, sessions, terminals). Reads, approvals and file saves are not.
- No retention job exists yet: the tables that hold sessions are immutable by design, and deleting from them needs a reviewed path and the owner's retention periods.
