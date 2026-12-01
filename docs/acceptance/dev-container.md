# DE-1: long-lived dev container (first slice)

Status: **partial** (2026-11-30). Code: `backend/app/adapters/sandbox/devcontainer.py`, hooks in `docker.py`, setting
`AGENT_SANDBOX_MODE=dev_container` (default `per_command`, so nothing changes unless chosen).

## What was built
`DevContainerSandbox` extends `DockerSandbox`: `acquire` starts one container per session (`codespy-dev-<session>`, same
flags as before: no network, read-only root, non-root, all capabilities dropped, memory, cpu and pid limits, tmpfs
`/tmp` and home, workspace bind-mounted). Every command and terminal is a `docker exec` into it. A command is killed by
its process tree (found through `/proc`), never the container; a timeout therefore leaves the person's own background
processes alone. New methods `processes(handle)` and `kill_process(handle, pid)`. `release` removes the container.
Files, revisions, checkpoints, disk quota stay on the host workspace as before.

## Verified (real Docker, `CODESPY_SANDBOX_IMAGE=codespy-sandbox:dev`)
- The shared sandbox contract suite passes on the new adapter (45 tests with the extra ones below; the old Docker
  contract, isolation and terminal suites still pass: 160 tests in `tests/agent/sandbox`).
- One container serves successive commands; a `nohup` process outlives its command, is listed, seen by a later command,
  and killed through `kill_process`.
- A timeout kills the command and its children but keeps another background process and the container.
- Container flags: network `none`, read-only root, pids limit equals the spec, `CapDrop ALL`, non-root uid.
- A fork loop is contained by the pids cap and the container stays usable.
- `release` removes the container. No containers are left after the suites.
- Lint, format, mypy, security inventory baseline unchanged; unit tests for the setting.

## Not done (differs from the plan's DE-1)
- **No `codespy-sbxd` daemon and no Unix-socket protocol.** `docker exec` gives the same persistence locally; the daemon
  is still needed for the hosted Fargate tier (HB-4). The plan's files/hashes/archive operations over the daemon are not built.
- Agent `run_command`/`run_tests` use the new adapter only when the setting is on; the old `DockerSandbox` is not removed.
- Kill switch within 5 s, the lifecycle states (idle, suspend), the 8-hour cap, the larger resource defaults (2 vCPU, 4 GiB,
  20 GiB), the persistent home and the `processes` API routes for the Ports view are not built.
- The interactive terminal path (`open_terminal`) inherits the exec form but has no dev-container test of its own.
- A command's leftover processes now outlive it by design (the port's old "do not outlive it" rule is not asserted for this adapter).

## Update: process routes (2026-12-01)
`GET /api/v1/agent-sessions/{id}/processes` lists what runs in the session's dev container (pid, parent, name, command cut to 200
characters) and `POST .../processes/{pid}/kill` ends one (never pid 1 or below; audit entry `process.killed`). Both need the
terminal capability, the session's owner and a live session; another sandbox kind or an ended session answers 409.
Tested with a fake service (access rules, shapes, pid guard, conflicts: 3 tests) and, from the earlier slice, the real container
methods. Not tested end to end through the API against a real container; the audit entry is not tested against the table.
Still not built from the plan's DE-1: the `sbxd` daemon, lifecycle states, the kill switch within 5 seconds, larger resource defaults.

## Update: kill switch (2026-12-01)
Engaging an organisation's kill switch now also stops its running dev containers at once: the admin route calls
`DevContainerSandbox.stop_org`, which closes the server bridges and `docker kill`s every container labelled with that organisation.
Verified on real Docker: one container stopped in under 5 seconds, another organisation's container untouched, and the stopped
session gets a fresh container on its next acquire. Journey and security suites (280 tests) pass. The workspaces stay. Not tested:
the HTTP route against a real container; a switch engaged while a command is mid-flight in the agent loop (the loop already stops at its next step).

## Update: an agent session on a real dev container (2026-12-01)
New journey test `backend/tests/agent/journey/test_dev_container_session.py` (real PostgreSQL at the current schema, real Docker, scripted model, run on the universal dev image and on the
slim sandbox image): the agent patches a file (approval), runs a command on the result (approval, output `2`), the session goes idle. Then the person, working in the same container outside the agent's
tools, starts a background process (`sleep 407`) and edits `README.md`. On the next message the agent's command runs **in that same container** and sees both the process and the edit, exactly one container
exists for the session, and the revision log reads `agent` (the patch) then `user` (the README edit, recorded before the agent's step by the DE-9 sync). Both tests (this and the per-command Docker slice) pass; no containers are left.
Not covered: a real model (Gemini or Bedrock), the HTTP stream and approval cards in the workbench against this container, the agent running while the person types in the same file at the same moment,
network modes, the server and terminal attached during the run.
