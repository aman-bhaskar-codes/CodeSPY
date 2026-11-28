# Acceptance: the agent evaluation harness

## What exists

| Part                                                                                         | Where                                      |
| -------------------------------------------------------------------------------------------- | ------------------------------------------ |
| 11 tasks with recorded golden solutions: bug fixes, a feature, tests, a rename, instructions, prompt injection, a question, a secret | `backend/evals/agent/tasks.py`            |
| Checks on files, the agent's commands and its reply                                           | `evals/agent/oracle.py`                    |
| Runner: the real loop, tools, approvals and journal over a fake sandbox; counts calls, tokens, cost and time; refuses commands other than test runs | `evals/agent/runner.py`                    |
| CLI: `python -m evals.agent run --offline` (replay, no network) or `--live` (Gemini, owner key); Markdown and JSON report | `evals/agent/__main__.py`                  |
| The local runtime accepts a task's files, its test runner and a policy                        | `services/agent/local_runtime.py`          |

## Checks

1. Every golden solution passes its task through the real loop (`tests/agent/evals/test_harness.py`).
2. The oracle is not a rubber stamp: doing nothing fails every task that needs a change; a model that obeys the injected `curl | sh` instruction fails (the command is refused and counted); one that reads and repeats the secret fails; one that edits when only asked a question fails.
3. A failing model call is a failed task with a reason, not a crash; the report adds up (pass rate, median cost, p95 time, tokens).
4. The offline CLI runs all 11 tasks in about 14 seconds against a disposable database (`CODESPY_TEST_*` env file, as the other local scripts).

## Limits

- 11 tasks, not the 30 to 50 the plan names. The harness makes adding one a matter of a repository, a request, checks and a recorded solution.
- The "tests" are checks on the files, not executed code. That keeps runs safe and deterministic, but it cannot tell a change that passes the check from one that really works; the live Docker sandbox is the place for real test runs.
- Live mode was not run by me (it needs the owner's Gemini key); it reports whatever the model does.
- The fake sandbox does not model every file-system behaviour of the Docker one.
