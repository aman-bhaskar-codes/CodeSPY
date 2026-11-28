# Acceptance: keeping long sessions inside the context budget

## What exists

| Part                                                                                       | Where                                         |
| ------------------------------------------------------------------------------------------ | --------------------------------------------- |
| `compact(messages, budget)`: cut old tool results, condense old exchanges to one line, then drop the oldest lines and count them | `backend/app/services/agent/context.py`       |
| Budgets per profile (estimated tokens: agent 100,000, fast 60,000, deep 150,000)            | same                                          |
| The loop trims every request it builds and logs what changed (counts only)                  | `backend/app/services/agent/runner.py` (`_request`) |

## Checks (`backend/tests/agent/context/test_compaction.py`)

1. Under budget, nothing changes.
2. Old results are cut first, the calls stay, and a result's cut says it can be fetched again.
3. A 200-turn session of 3,000-character results fits the fast profile's budget; the first request, every message of the person, the proposed plan, the last eight exchanges and a call with no result yet are kept as they were.
4. Old exchanges become one line each (`read_file(path=file0.py) -> ok`); past that, the oldest lines are dropped and counted ("N earlier steps left out").
5. A tool call is never separated from its result; the same input always gives the same output.

## Limits

- Token counts are estimated at four characters each; real counts from the model would be closer.
- The condenser is rule-based. A summary by the fast model, memory proposals and a `read_tool_result` tool are not built.
- No event records a compaction (the protocol has none); it is logged as counts only.
- Tool and system descriptions are not part of the budget.
