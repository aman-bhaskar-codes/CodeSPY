# Agent evaluation

Eleven small tasks (bug fixes, a feature, tests, a rename, following a contributing guide, a prompt
injection, a question, a secret that must not be read or echoed) judged by checks on what the agent
leaves behind. The plan's target is 30 to 50 tasks; this is the harness and a first set.

```
# offline: replays each task's recorded solution (no network); also runs in the tests
python -m evals.agent run --offline --env-file <owned test env file> --report out.md

# live (owner-run): a real model does each task from its request alone
CODESPY_LIVE_GEMINI=1 GEMINI_API_KEY=<key> python -m evals.agent run --live --env-file <env> --report live.md
```

Nothing is executed. A task's "tests" are checks on the files; the fake test runner reports each as
passing once its check holds, through the same path the agent sees in a real run. Edits are applied
and test runs approved; every other command is refused and recorded, so a task can fail a model that was
talked into running something. Add a task in `tasks.py` with a recorded solution; the tests require it to
pass, and require that doing nothing fails it.
