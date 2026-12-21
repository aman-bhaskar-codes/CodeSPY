# Proof of work: what was run, how to run it again, what is not verified

Each row is a capability, the command that shows it, and the record of the last run. Details sit in the linked acceptance documents. "Not verified" is
listed on purpose: those items have code and tests but were never exercised against the real thing.

## Reproduce

Backend (needs Docker for the disposable PostgreSQL the harness owns and removes):

```bash
r() { uv run --frozen --all-packages --all-groups "$@"; }
r python scripts/phase2_db.py prepare --connected --env-out work/run.env
set -a; . work/run.env; set +a; export CODESPY_TEST_SCHEMA_TARGET=head
(cd backend && r pytest tests/unit tests/agent tests/security -p no:cacheprovider)
r python scripts/phase2_db.py cleanup --env-file work/run.env
r ruff check . && r ruff format --check . && r mypy --config-file backend/pyproject.toml backend/app
r python scripts/security_inventory.py --check
```

Frontend: `npx tsc --noEmit`, `npx eslint src tests`, `npx vitest run` in `frontend/`.

Real Chrome against the live local stack: `scripts/vscode_connected_tests.sh tests/vscode/connected/<spec> --reporter=list`. The routed specs also need
`CODESPY_ROUTING_E2E=1 AGENT_WORKFLOW_ROUTING=local CODESPY_ROUTING_FIXTURE_MARKER=none`.

## Capabilities and evidence

| Capability | Shown by | Record |
| --- | --- | --- |
| Agent loop: read, plan, patch with approval, run tests, repair | `tests/agent/journey/test_vertical_slice.py`, connected `agent.spec.ts` | `agent-loop.md`, `mvp-day1-2.md` |
| Plan mode (reads and plans, changes nothing) | `tests/agent/journey/test_plan_mode.py` | `agent-loop.md` |
| Take-over: typed workbench actions, done-gate, per-turn ceilings | `tests/agent/test_done_gate.py`, journey tests | `mvp-day1-2.md` |
| Pinned skills and `load_skill`, every skill replayed | `tests/agent/journey/test_skill_replays.py`, `test_workflow_skills.py` | `mvp-day1-2.md` |
| Cited, server-checked claims (`cite_claim`): verified, unverified, contradicted | `tests/agent/journey/test_cited_claims.py`; connected citations spec (chips plus a Problems warning) | `mvp-day1-2.md` |
| Reverse-engineering Blueprint, cited claim, Improve plan | `scripts/demo_reverse_engineer.py` (offline, no model) | `mvp-day1-2.md` |
| Browser repair demo (replay, drives, commit variants) | `scripts/demo_browser_repair.py --replay [--drives|--commit|--record]` | `mvp-day1-2.md`, `browser-actions.md` |
| Agent session manager: grouped sessions, inline approvals | `SessionManager.test.tsx`, connected Agent Sessions spec | `mvp-day1-2.md` |
| Accessibility (axe) at 1280 and 390 px in real Chrome | `tests/vscode/connected/agent-a11y.spec.ts` | `mvp-day1-2.md` |
| Agent panel survives a workbench reload | connected reload spec, `afterServices.test.tsx` | `mvp-day1-2.md` |
| Security boundaries (uploaded code never runs in API, worker, analyzer or scanner) | `tests/security`, `security_inventory.py --check` | `execution-boundary.md`, `docker-sandbox.md` |
| Hosted single-host configuration is consistent | `tests/unit/test_host_env_example.py`, `docker compose config`, `caddy validate` | `operator-single-host-runbook.md` |

Last full backend run: `tests/unit`, `tests/agent`, `tests/security`: 1140 passed, 162 skipped, 0 failed. Frontend vitest: 549 passed.

## Not verified

- A live model (Gemini or any other) citing claims, driving the browser, or finishing a task. Every agent run above uses the scripted local model or recorded turns.
- `docker compose up` of the hosted stack on Linux, a real certificate from Caddy, and real GitHub sign-in.
- Push notifications, parallel-session limits under load, the sessions view at 390 px, and the inline approval answer on the live stack.
- The nine open dependency alerts are all in the scanner image, which pins Semgrep 1.179.0 (and through it `mcp`, `wcmatch`, `opentelemetry-api`).
  They are a documented exception in `infra/scanner/README.md`; bumping Semgrep needs the scanner requalified.
- A citation check proves the quoted text is in the cited lines. It does not prove the claim follows from the quote.
