# MVP four-day plan: Day 1 and Day 2 acceptance record (2026-12-20)

Branch `feat/git-readiness`, local commits only after `27b5a3d` (not pushed). Commits carry only the owner's name.
"Verified" means a command ran and passed here; "built" means code and tests exist but the thing was not run end to end.

## Gate numbers (Mac, arm64, PostgreSQL 16 from the owned harness)

| Gate | Result |
|---|---|
| `ruff format --check .` | 1409 files formatted |
| `ruff check .`, `mypy backend/app` (503 files), security inventory | clean, clean, baseline matches |
| Backend `tests/agent` + `tests/unit` with the agent journey suite at schema head | 983 passed, 161 skipped |
| Frontend `tsc -b`, `eslint` (src, tests), `vitest` (83 files) | clean, clean, 505 passed |
| Connected browser spec `takeover-demo.spec.ts` (real Chrome, local API, demo agent) | 2 passed, three fresh stacks |
| Not re-run in this record | the other connected specs, the Playwright axe spec, retrieval and phase suites outside `agent` and `unit`, the Gemini live evals |

`prettier --check` fails on 38 older files under `frontend/src` (generated SDK, theme JSON, several older tests, and the generated agent fixture, which must stay as the generator wrote it). CI does not run it on the frontend. `eslint` ran out of memory locally on the git-ignored `dist-vscode` build output; it is now in the ignore list.

## Plan tasks against evidence

| Task | State | Evidence or gap |
|---|---|---|
| 1.0a tokenizer cache | verified | script, tests skip with a reason |
| 1.0b migration chain | verified | 3 passed on a fresh cluster; also migrated to head on a fresh cluster with `roles.sql` |
| 1.0c `demo_browser_repair.py --replay` | verified | `scripts/demo_browser_repair.py --replay` passes on a fresh stack: 3 runs in a row after the last change, 5 of 6 runs since adding a pause between turns (one run stopped on `step_limit` after a browser check timed out and was asked again). `--live` is written but not run (owner key and go-ahead) |
| 1.1 baseline numbers | verified | table above; connected specs one by one: agent 4, files 5, search 3, settings 1, terminal 2, takeover-demo 2 passed (17 in 2.4 min); 3 skipped by design (`blueprint-improve` needs a published Blueprint, `new-project` needs the admission worker (covered by the replay demo), the routing replay in `agent.spec.ts` needs the routing fixture) |
| 1.2 take-over policy and `workbench_action` | verified | policy, tool, endpoint, audit; `run_tests` allowlist bug fixed on Day 2 |
| 1.3 skills manifest, loader, `load_skill` | verified | 8 pinned skills; routing evals only collected, not re-scored |
| 1.4 research service | **partly** | `fetch_page` + `web_search` + `web_fetch` run in the host process; no separate research container; SearXNG ran once and the client parsed live results; not yet through a session |
| 1.5 screenshots and UI punch list | done | frames from a recorded replay; eight ranked findings in `ui-punch-list.md`; none fixed yet |
| 1.6 hosted-single compose | built and rehearsed | image builds, migrates, starts, restarts; SearXNG service added to the compose file with the project's pinned digest, started once with the compose hardening (read-only, tmpfs, cap-drop ALL, no-new-privileges; on Docker Desktop with a published port, not host networking), answered JSON, and `SearxSearch` parsed 8 live results; the read-only root logs one harmless `update-ca-certificates` error; `compose up` itself, Caddy TLS and sign-in unverified |
| 1.7 agent worker in the host | done differently | `app.host_main` runs API, agent runtime, worker, retention; not a `worker_main` operation |
| 2.1 bridge | built, partly verified | open file and terminal verified in Chrome; reveal range, diff, problems, preview handlers untested in a browser; follow-mode pause (3 s after the person types or clicks) added in the audit, unit-tested only |
| 2.2 Agent drives toggle, Stop | verified in Chrome | Stop retry fixed; the 1 s acknowledgement is not measured (the spec allows 5 s) |
| 2.3 done-gate | verified | counts only a green `run_tests` receipt; skill `verify:` lines are advisory |
| 2.4 skills | built | four skills; no replay run per skill |
| 2.5 research tools | built | injection test is at the tool layer; no model resistance test |
| 2.6 approvals queue, per-file review, errors | built | vitest only; no axe, no connected spec, no browser look |
| 2.7 Gemini states | built | stand-in responses; real 429 body shape unconfirmed; no live call |
| 2.8 composed-stack rehearsal | partly | image, Postgres, migrations, admission, session container verified separately on the Mac; never as one `compose up` |

## Defects found by running things (all fixed)

`run_tests` still asked while the agent drove; Stop could leave Agent drives on; `roles.sql` lacked the `p2_*` roles the migrations grant to; a container restart stopped on the worker's exclusive workspace marker; `eslint` could not lint with a local build present.

## Known risks going into Day 3

- Eight local commits are unpushed; CI has not seen them. The last CI fix (`27b5a3d`) was pushed; its result was not read.
- `take_over` is read untyped on the client because the generated SDK has no field for it.
- Error kinds in the panel are matched by code prefix; the server has no formal list.
- The host rehearsal could not exercise Linux host networking, Caddy certificates or the real GitHub sign-in.
- The default entry (`/` or `/vscode.html`) is undecided, and the workbench has not been run under a strict CSP.
- Live Gemini has not been run since Day 1 changes; the free tier lets Google use content, so use synthetic repositories only.

## Day 3: commits by the person

Each session's workspace is already a real Git working tree when `AGENT_SANDBOX_GIT=1` (the hosted example now sets it), and the
workbench's own Git extension supplies the Source Control commit box. What was missing was the author: commits carried a placeholder.
The signed-in person's name and address are now set in the repository at session start (`services/workspace/author.py`; a GitHub
person with a plain login gets GitHub's no-reply address, anyone else an address that cannot receive mail).

Evidence: unit tests for the derivation and the spec's refusal of header-breaking characters; a journey test that the sandbox is asked
for the persons identity; a real-container test (8 passed) that a commit is by the person while the import commit stays by the system;
and `scripts/demo_browser_repair.py --replay --commit`, where the agent writes `server.py` with Agent drives on, the person sees it in
Source Control, types a message and commits, and `git log` in the session container shows the person as author. Backend unit and agent
suites: 1001 passed, 162 skipped.

Not done or not verified: the agent's proposed message is not wired into the commit box (the review skill only reports it in chat);
push was not run (needs a disposable remote and the credential relay); only the replay path ran, not live Gemini.

## Day 3: panel foundations (agent UI, phase A)

Browser checks read as a numbered list of steps in the approval and in the tool card; "Always allow" names what it covers; the cost line
says (estimate); a long first message collapses behind Show more; the Agent drives row is a banner with a warning edge when on. vitest 516
passed (85 files), including an axe pass over the approval state (structure and names; contrast is not checked in jsdom). Recorded demo
shows the list and the estimate label.

A real defect found on the way: the runner's backstop cut every command at 20 seconds whatever its own plan allowed (browser checks 40 s,
`run_tests` up to 600 s). It now follows the plan's limit plus 5 s (`test_exec_guard.py`, fails without the fix). This also explains the
demo's occasional "took too long" on the second browser check.

Not done in phase A: turn grouping, the port notification covering the composer during an approval, hiding `tasks.db`, the status-bar
warning count (punch list items 5, 7, 8), contrast and 390 px axe checks in a browser.

## Day 3: artifacts (agent UI, phase B)

Worked out from the session's own events, nothing stored: a Task list above the conversation (the agent's plan steps when it wrote one,
otherwise what it did this turn, in words, with failed steps and failing tests marked, counted "N of M done", folds away); a Walkthrough at
the end of a turn (files changed, tests, browser checks, how often it asked, and what is still open); step comments on a plan approval
(rejecting sends them back to the agent as one message). vitest passed in full; axe over both cards (structure and names).
Recorded demo shows the Task list moving through six steps, including the failing check before the fix, and the Walkthrough at the end (2 files, 2 browser checks with 1 passed, asked 6 times, nothing open).

Not done: a stored plan document the agent can revise in place, diff links in the walkthrough, comments on an approved plan. A failed step stays
red after a later retry passes (the list does not yet say it was retried).

## Day 3: browser run pictures (agent UI, phase C)

The browser-check tool now keeps one small picture per step (JPEG, 640x400, at most 12, each at most 30 KB; a failed step gets one too).
They are validated on the API side (real JPEG header, bounded size, tied to a real step), stored in the encrypted session journal under
`frames:<call id>` (no migration; the tool counts and receipts skip those ids), announced in the event log only as `frame_count`, and
served by `GET /api/v1/agent-sessions/{id}/tool-calls/{call}/frames` for the session's owner (`Cache-Control: private, no-store`). The
panel offers "Show N pictures of this check" and fetches only when asked. The model never receives them; labels are built from the steps
and leave out typed values.

Risks to keep in mind: a picture shows whatever the page shows, so a secret rendered by the previewed app is visible to the session's
owner (it is not sent to the model or the event log). Pictures live as long as the session's journal and follow its retention.

Found by the demo: replaying a finished tool call re-announced completion without the count, which clashed with the first
announcement and left the run silently waiting. The count is now kept in the receipt and reused (`test_tool_frames_store.py`).

Checked: backend tests for the picture checks, the store and the route; frontend tests including an axe pass; the recorded demo passes
and its spec opens the pictures and checks they decode. Not checked: a person looking at a picture in the open filmstrip (the spec
asserts it decodes, the recording ends before the click), contrast, 390 px layout, live Gemini runs.

## Day 3: agent manager (agent UI, phase D)

The Agent Sessions view is now a manager. Sessions sit in sections by what they need from the person ("needs you", "running",
"finished"; empty sections are left out), each row shows the start of the agent's last reply, cost and age, and a line at the top says
how many need the person (the page title carries the count too, so it shows from any tab). A session waiting for the person lists what
it asks, in words (a browser check as numbered steps). A low-risk tool call can be allowed once or denied from the list; everything
else (file changes, a plan, publishing, a medium or high risk tool) says "Open to review" and opens the session, so nothing with
consequences is answered without reading it in the panel. "New session" starts another session on the current repository and snapshot.

Backend: `GET /agent-sessions` items gain `last_message` and `waiting` (approval id, kind, title, detail, risk), read from the session's
events and open approvals for sessions that are waiting only (`test_session_manager_summary.py`).
Also from the punch list: a newly opened port is listed without a pop-up over the panel (item 5), and database files are out of the
Explorer by default (item 7). Item 8 (warning count in the status bar) was not looked into.

Checked: vitest (rows, sections, inline answers, axe), backend journey tests on PostgreSQL, and the connected Agent Sessions spec on the
real stack. Not checked: answering a waiting session inline on the real stack (covered by unit tests only), a push notification when the
tab is in the background, limits on parallel sessions, contrast, 390 px.

## Day 3: reverse-engineering demo step

`scripts/demo_reverse_engineer.py` replays, offline, the path from a published Blueprint to an edit: on a throwaway stack, Chrome opens
Structure, selects the cited claim "pyproject.toml declares ...", starts Improve in Plan mode, approves the plan, reviews and applies the
edit. The scripted model asserts it received the claim's source digest, so the citation reaches the agent. It passed (one Chrome test,
about 15 s). The script was an untracked fixture that had gone stale (the remote-targets hook gained a second argument); it is now in the
repository.

Not covered: the Reverse engineer button itself (the script publishes the Blueprint without a model), a live model reading a real
repository, and joining this step to the browser-repair demo into one recording.

## Day 3: per-skill replays

`backend/tests/agent/journey/test_skill_replays.py` replays each of the eight bundled skills as a recorded session on PostgreSQL: the
scripted model loads the skill by name, the next model request must carry its pinned text (and its verification line) as the tool's answer,
a skill that names a test run has the agent run it, and no approval card, error or patch appears. A deliberately wrong expectation made all
eight fail, so the check is not vacuous. With the rest of `tests/agent` and `tests/security`: 966 passed, 162 skipped, 0 failed.

Not covered: that a real model chooses the right skill or follows it (needs a live run), and a skill's effect on a repository beyond
loading and verifying.

## Day 3: cited, checked claims (reverse engineering)

Finding: the agent event contract and the panel already had cited claims (`evidence.claim`, claim chips, contradicted claims as problems),
but nothing in the agent loop ever produced one, so a reverse-engineering answer had no checked citations.

Added the read-class tool `cite_claim` (no approval): the model states a finding with a file, a line range and a short exact quote. The
server reads those lines from the workspace and checks the quote (whitespace-insensitive): found, *verified*; file or lines missing or
quote not in them, *contradicted* (also a Problems entry); no quote, *unverified*. Credential files cannot be cited. The runner announces the
claim as `evidence.claim`, tells the model the verdict as the tool's answer, and the next assistant message carries the claim ids so the
panel shows them under that answer. Tests: `test_cited_claims.py` (four verdicts, the answer's claim ids, a refused credentials file) and
the three tool-list tests now expect `cite_claim`. The full `tests/agent` plus `tests/security` run gave 965 passed, 3 failed (the tool-list
expectations), 162 skipped; after updating those three, they and the new tests pass together (61 passed). The full suite was not re-run after that edit.

Not done: the check proves the quote is in the lines, not that the claim follows from it; no browser replay shows the chips with a
recorded model; the `trace-feature` skill text does not yet tell the model to cite (changing a pinned skill needs a new version).

### Cited claims: skill version and browser check

The `trace-feature` skill is now at `v2` (`v1` stays on disk unchanged; `VERSIONS` in `workflow_skills.py` selects it and the pinned digest
was updated): it tells the model to record each finding with `cite_claim` and to fix or drop a claim that comes back contradicted. The
local demo model cites two findings for a read-only question, one of them wrong on purpose. A connected Chrome test
("a reverse-engineering answer shows its citations ...", needs `CODESPY_ROUTING_E2E=1 AGENT_WORKFLOW_ROUTING=local`) passed: the answer
lists one verified and one contradicted citation, and the status bar shows the warning for the contradicted one. Backend `tests/unit`,
`tests/agent` and `tests/security`: 1140 passed, 162 skipped, 0 failed; ruff, mypy and the security inventory are clean.

**Found, not fixed (predates this work):** the connected test "the Agent timeline replays the routed catalogue and pending approval after
reload" fails after the page reload, and failed the same way on commit `f36b23d`, before the Day 3 agent UI work: the secondary side bar
comes back open and empty ("Drag a view here to display") and toggling it does not fill it. A person who reloads the workbench sees an empty
Agent panel. The test is skipped unless the routing fixture is set, which is why it went unnoticed.

### Joined demo: build, break, trace with citations, fix, prove

`scripts/demo_browser_repair.py --replay [--record]` now has one continuous story: the agent builds the task tracker, starts the preview, shows
the Open filter failing in a browser, traces the filter and cites two findings (the option's lowercase value, and the capitalised comparison in the
page; the server checks both against the file), patches, and proves the fix with a second browser batch. The connected spec asserts both
citations appear under the final answer as verified, none contradicted, and that the status bar ends on "No Problems". It passed in 1.2 minutes
(`CODESPY_DEMO_CITES=1` is set in replay mode only, so live runs are not held to the scripted citations). `--record` writes the video to
`work/demo-browser-repair-results/*/video.webm` (git-ignored).

### Minimal website, asked in one sentence (live model)

`scripts/demo_browser_repair.py --live --website [--record]` runs `new-project-website.spec.ts`: a New Project, Agent drives on, Build and preview on,
and one prompt asking for a minimal website (heading, paragraph, a button that shows a message). The agent writes `public/index.html`, launches the
preview and clicks the button in a browser check by itself; the test only watches, then checks that no approval was needed, the file has the heading,
and the preview shows the message after a click. Live mode only (the recorded turns do not build a website). **Not run yet**: it needs the owner's
billing-disabled Gemini key; the spec is type-checked and lists, but has never run against a model.
