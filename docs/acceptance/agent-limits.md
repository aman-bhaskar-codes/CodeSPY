# Acceptance: agent rate limits

## What exists

| Part                                                                                          | Where                                            |
| --------------------------------------------------------------------------------------------- | ------------------------------------------------ |
| Token buckets per organisation, person and kind of command, taken with one statement in PostgreSQL | `backend/app/services/agent/limits.py`, migration `0056_agent_limits.py` |
| Messages: ten a minute; new sessions: ten an hour; terminals: ten, then one a minute          | `AgentLimits` defaults                           |
| At most three sessions running at once per person                                              | `LimitService.check_running`                      |
| A daily cost cap per organisation (USD 50 per UTC day): every model call first reserves an upper estimate while holding the organisation's spend row lock, then settles the real cost exactly once; a refused reservation stops the turn (`cost_limit`, reason `spending_budget_exhausted`), the loop also stops at its next step when the cap is reached, and new messages are refused until midnight UTC | `agent_daily_spend`, `agent_spend_reservations` (migration `0058`), `LimitService.reserve/settle/release`, `runner.py`, `commands.py`  |
| Refusals are HTTP 429 with a stable code and `Retry-After`                                     | `app/api/application.py` (`RateLimited`)         |

## Checks (`backend/tests/agent/journey/test_limits.py`)

1. A bucket empties, refuses with the wait, and refills with time; buckets are separate per kind and per person.
2. Twelve simultaneous requests against a bucket of five: exactly five succeed.
3. Messages are limited through the real commands; the running-sessions cap ignores the session's own run.
4. The daily cap stops the loop after the step that crossed it (one error event, session idle), refuses new messages with the time until midnight, and a replayed step does not charge twice.
5. Over HTTP a limit is a 429 with `retryable: true` and a `Retry-After` of at least one second.

## Limits

- The numbers are defaults in code; there is no organisation policy to change them yet, and no per-plan entitlements.
- The spend total counts model charges as the adapter estimates them. A crash between the receipt and the settlement is closed on resume (the replayed receipt settles once). A crash after the model ran but before its receipt is repeated on resume, and the first run's real cost is unknown: only the second is charged. A call that fails after partial output is released, not charged.
- A subagent's model cost (reported by a read tool) is still added directly to the day total, once per tool result; it is not reserved.
- Only commands that start work are limited (messages, sessions, terminals). Reads, approvals and file saves are not.
- Retention is separate: see [agent retention](agent-retention.md).

## Reservations (`backend/tests/agent/limits/test_reservations.py`)

Two sessions race for the last dollar (one wins); a reservation counts until settled or released; replaying a settled call changes nothing; a settlement with no reservation charges nothing; the session cap behaves like the organisation cap; a turn reserves then settles once; a refused reservation stops the turn with `cost_limit`; an unstarted call is released; both crash windows; the one-hour sweep (settle with a receipt, release without). Run on PostgreSQL at the schema head: `backend/tests/agent` 581 passed, 88 skipped (Docker sandbox cases).
