# Acceptance: the agent loop

Scope: the loop that runs one agent turn end to end with a scripted model: it reads, proposes a patch, waits for approval,
applies it, runs the tests, and reports. Policy is in [ADR 0008](../adr/0008-agent-runtime-and-execution-policy.md); the
events are the [agent event protocol](agent-protocol.md); the tools are in the read, edit and exec acceptance notes.

## What exists

| Part                                                                                 | Where                                                 |
| ------------------------------------------------------------------------------------ | ----------------------------------------------------- |
| Model port (streamed text, tool calls, usage) and a scripted model for tests         | `backend/app/ports/agent_model.py`, `adapters/model/` |
| The loop: replay, dispatch, approvals, limits, interrupt, cancel                     | `backend/app/services/agent/runner.py`                |
| Effect journal: encrypted intent, started and receipt records, written once          | `backend/app/services/agent/journal.py`               |
| Policy defaults: reads allowed, edits and commands asked, plan mode refuses the rest | `backend/app/services/agent/policy.py`                |
| Session lease, interrupt and cancel flags, status changes                            | `backend/app/services/agent/control.py`               |
| Approval records with a 30 minute expiry and session rules                           | `backend/app/services/agent/approvals.py`             |
| Commands and their HTTP routes (message, approval, interrupt, cancel, mode)          | `services/agent/commands.py`, `api/agent_routes.py`   |
| Tables and guards (revision `0052_agent_effects`)                                    | `backend/alembic/versions/0052_agent_effects.py`      |
| System prompt `coding_agent/v1`, pinned by digest                                    | `backend/app/agents/prompts/coding_agent/v1/`         |
| Tests                                                                                | `backend/tests/agent/journey/`                        |

## The three acceptance checks

1. **The scripted scenario completes with every event in order.** The model reads `src/app.py`, proposes a patch, the
   person approves, the patch is applied (one workspace revision), the model runs the tests, the person approves, the
   result is parsed, and the model reports. The test asserts the exact event sequence, gap-free `seq`, the status
   changes (`running`, `waiting_approval`, `running`, `waiting_approval`, `running`, `idle`), and that nothing was written
   before the first approval. `test_the_scripted_scenario_completes_with_every_event_in_order`.
2. **A worker killed mid-command reports `outcome_unknown` and never runs the command again.** The command's execution is
   killed after its first output; the journal holds `intent` and `started` and no receipt. The next run records an
   `outcome_unknown` receipt, tells the model so, and the sandbox saw exactly one execution.
   `test_a_worker_killed_mid_command_reports_outcome_unknown_and_never_reruns_it`.
3. **Rejecting the patch returns `denied` to the model and leaves the workspace unchanged.** File hashes before and after
   are equal, there is no revision, and the model's tool message starts with `[denied]`.
   `test_rejecting_the_patch_returns_denied_to_the_model_and_leaves_the_workspace_unchanged`.

## Other behaviour that is tested

- **Restart safety:** a session waiting for approval continues in a new process with a model that knows nothing of the old
  one; finished model replies and tools are replayed from the journal; running a finished turn again changes nothing.
- **Interrupt and cancel:** an interrupt stops before the next tool and the session continues afterwards; a cancel while
  waiting ends the session and closes its workspace; an abandoned turn's open tool calls are closed as `denied` when a new
  message arrives.
- **Limits:** step, tool-call and cost limits stop the loop with a stated reason; a model failure is reported as a retryable
  error and the turn can be retried.
- **Modes:** plan mode offers no edit or command tools and refuses them if asked; the mode changes only between turns.
- **Approvals:** answered once, expired after the time limit (the expiry is kept), session rules apply only when approved
  with that scope.
- **Lease:** one loop per session; a loop that loses the race does nothing; an expired lease is taken over.
- **Journal and tables:** records are encrypted with their identity as associated data, cannot be changed or deleted, and a
  row copied under another id does not decrypt; the database refuses inconsistent lease and control values.
- **HTTP:** the five command routes enforce CSRF, idempotency and ownership, and drive a session end to end.
- **Real containers:** the same slice runs a real command on the patched workspace (`pytest -m sandbox`).

## How to verify

```
cd backend
uv run python ../scripts/phase2_db.py prepare --env-out <file>; set -a; . <file>; set +a
CODESPY_TEST_SCHEMA_TARGET=head uv run pytest tests/agent/journey/test_vertical_slice.py -q
CODESPY_TEST_SCHEMA_TARGET=head CODESPY_SANDBOX_IMAGE=codespy-sandbox:dev uv run pytest -m sandbox tests/agent/journey -q
```

## Not in this step

- **The loop is not yet started by the job queue.** A DB lease and a scheduler hook stand in for the worker operation;
  adding the queue operation needs a new job-operation constraint and contracts, and the loop needs no change for it.
- Plan mode with approval, checkpoints and restore, and the sessions list are described in [sessions, checkpoints, mode](agent-sessions.md).
- Applying part of a patch is described in [the agent client and the server](agent-client-connection.md).
- No checkpoints or restore points, no planning mode that writes a plan, no sub-agents, no real model (the scripted model
  only), and no cost reservation (usage is settled after each model reply).
- Approvals are answered through the API; the browser side is a later step.
