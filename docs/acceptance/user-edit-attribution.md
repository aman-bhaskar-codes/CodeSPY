# DE-9 (first slice): the person's edits are recorded as theirs

Status: **partial** (2026-12-01).

## What changed
- Before each model step the agent loop now calls `workspace.sync(author="user")`: whatever changed in the workspace since the last
  revision (editor, terminal, extension) is recorded as one revision authored `user`, so it is not credited to the agent's next command.
  A sandbox that cannot be read leaves the step to run on what it knows.
- `WorkspaceService.open` now keeps one open workspace per session in the process. Before, every `open` took a fresh snapshot of the
  file hashes, so an edit made between two turns was absorbed silently and never recorded. The agent, a terminal and any reconciler now
  share the hashes of the last revision and one lock. `close` forgets it.

## Verified
- New journey test `tests/agent/journey/test_user_edit_attribution.py`: a file written outside the tools between two turns appears as a
  `user` revision at the next step (it failed before the shared workspace change, which is how the gap was found).
- Agent and security suites against a database at the current schema, with no failures (about 790 tests; 77 skipped because they need a
  sandbox image, they were run separately for the Docker adapters earlier). Lint and mypy clean.

## Not done
- No periodic reconciler (every 60 s of activity, at checkpoint, on suspend) and no hook from gateway connection events: the shared
  workspace makes it possible but it is not built.
- Not tested against the Docker dev container; the open-workspace cache is per process, so a second API process would keep its own baseline
  (the revision log itself stays correct because each process records only differences from its own baseline).
- The 300 ms for 10,000 files target is not measured.
