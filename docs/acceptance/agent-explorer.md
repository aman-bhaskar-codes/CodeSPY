# Acceptance: the explorer subagent

## What exists

| Part                                                                                          | Where                                              |
| --------------------------------------------------------------------------------------------- | -------------------------------------------------- |
| `delegate_explore(question)`: a read tool offered in plan and act mode that starts an explorer  | `backend/app/services/agent/tools/explore_tools.py` |
| The explorer: its own short loop (at most 8 steps) on the fast profile with only the read tools; reads asked for in one turn run together; the report is bounded to 6,000 bytes | `backend/app/services/agent/explorer.py`            |
| Its model calls are paid for: their cost is added to the day's spend                            | `runner.py` (`_read`)                               |
| A tool may declare its own time limit (the explorer's is 120 seconds)                           | `tools/base.py`, `tools/registry.py`                |

## Checks

1. The explorer reads two files in one turn and reports; it is shown only the read tools (no editing, no commands, no `delegate_explore` of its own), and anything else it asks for is answered "no tool named".
2. After its steps are used it is asked once more, without tools, for what it has; a huge report is cut; a model failure reaches the caller.
3. Through the real loop in plan and act mode: the main agent's timeline shows one `delegate_explore` call, the explorer's own reads are not shown, the main agent sees the report as that call's result, and all four model calls are charged (`tests/agent/journey/test_delegate_explore.py`).

## Limits

- Only the explorer runs reads in parallel; the main loop still runs its own tool calls one after another.
- The explorer's steps are not events of the session; only its summary line and cost are.
- A restart in the middle of an exploration runs it again from the start (its model calls repeat).
- The report is a summary written by a model reading files; the main agent is told to read before editing.
