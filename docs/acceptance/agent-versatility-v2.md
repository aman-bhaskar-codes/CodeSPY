# Agent versatility, execution plan v2: what is built and what is proven

Status as of 2026-12-21, written from the commits on `feat/git-readiness` after `60b2df2` (pushed to PR #89,
head `d83370b`). **The IDE is not qualified.** The plan's final milestone (paired live evaluation, a
published matrix) has not been run: the live models ran out of free quota on every long attempt, and the
plan's kit folder (manifest, loader, scenarios, pilots, the 16 native guides) is not on this machine.

Evidence levels, the plan's own words:

- **Implemented**: the code exists.
- **Tested in isolation**: unit, journey or real-container tests pass without the live model.
- **Connected replay verified**: the browser workbench specs pass with the scripted agent.
- **Live Gemini verified**: a real model did the user's path and the result was independently checked.

Nothing below reaches the fourth level except where stated.

## Matrix

| Milestone | What was built | Implemented | Isolation | Connected replay | Live Gemini |
|---|---|---|---|---|---|
| 0 Baseline | the plan's seven baseline suites (89 tests) match the plan | yes | yes | n/a | n/a |
| 1 Native guides | **not built** (needs the kit's 16 guides, loader and manifest) | no | no | no | no |
| 2 Routing and evidence | a browser check proves work only if it asserted, held, left no page error or missing linked file, and is the latest result; a shell command revokes earlier proof; an approved plan keeps the conditional tools it was offered; plain "make/create a new thing" selects the starter guide | yes | yes (mutation-checked) | agent, a11y and take-over specs: 10 passed, 2 skipped | rate limited twice; not confirmed |
| 3 Notes pilot | independent live checks (fresh page, blank submit stores nothing, search follow-up) in the New Project spec, which opens a click-to-open form before saving; the repair note names what the last browser check lacked (no assertion, failed, page errors, missing files), gives a batch to copy, and is also sent to the model as a message | yes | gate unit tests and a journey test | not run for this pilot | no full pass. Best run (flash-lite): the agent's own check was accepted, a note saved and survived a reload, a fresh page showed it and a blank submit stored nothing; then the search follow-up ran out of quota. Main model: server error, then quota spent |
| 4 Portfolio and design | linked files (CSS, scripts, images, fonts, stylesheet `url()`) fetched from the session's own preview into an exact manifest the browser serves; missing files named and not counted as proof; `viewport` mobile/tablet/desktop and `assert_fits` overflow check; one optional `capture` review picture shown to Gemini behind `AGENT_MODEL_IMAGES=1` | yes | yes, including the real browser image | not run | not run; Gemini has never received a picture |
| 5 Existing projects | repair must see a failing run before its first edit (refused once); review requests route to the read-only route with the review guide | yes | yes (journey tests) | not run | not run |
| 6 Data-heavy | independent concurrency probes: double booking, oversell, repeated transaction; each passes a correct server and catches a racy one | evaluator code | yes | n/a | no example app built or probed |
| 7 Framework runtimes | pinned React starter image (143 packages, exact versions, lockfile rules, inventory); the agent's `build_react_app` tool (stack choice "React", prefix `/build-react`, `AGENT_REACT_STARTER_IMAGE`) typechecks, tests and builds the project's `src/` with no network and writes the bundle to `public/`; it runs without asking when the person hands the session over | yes | yes (real image, offline; journey tests) | the stack selector is unit tested | two live runs on `gemini-3.5-flash-lite` built a counter app, fixed a typecheck error, previewed and checked it; the second with no approval prompts. One small app, one small model |
| 8 Advanced demos | demo-boundary scanner (secrets, real cards, real providers, infrastructure commands, missing demo labels) and a tenant-isolation probe | evaluator code | yes | n/a | no demo built |
| 9 Final qualification | this document | n/a | n/a | specs above re-run once | **not run** |

## Known gaps, stated plainly

- **No full live pass of the notes pilot.** The lighter model skipped assertions until the repair note was
  made specific and sent as a message; after that its own check was accepted and three of the pilot's
  four independent checks passed, but the search follow-up never completed (quota). The main model has
  not completed any pilot (a server error, then quota). The pass rate is unmeasured.
- **React is wired but thinly proven.** Two live runs of a tiny app on the smaller model. The plan's hard
  refresh, lazy chunk and history-fallback checks are not done, and the starter has no router. The API and
  combined profiles were not requested and are not built (an API starter needs a PyPI download approval).
- **Evaluator code is not product code.** The race probe, tenant probe and boundary scanner live under
  `backend/evals/` and are not run by the agent. No generated app has been run through them. The boundary
  scanner is static and keyword-based; it can miss an unlisted provider host and can flag a harmless word.
- **Milestone 1 is blocked**, so milestones 3 to 8 have no guide that teaches the agent the practices the
  checks demand (unique transaction ids, minor units, mobile checks, demo labels).
- **Image input is unproven against the real API.** The `inlineData` placement follows Gemini's documented
  format and the adapter test, not a live call. Visual comparison against a reference is not built.
- **Browser flake, fixed.** Under load a Chromium renderer could crash while opening its page
  (`Target crashed`) or the first page load could pass 3 seconds; the container now retries the crash once
  and allows 15 seconds. Four-way parallel runs: every one failed before, 12 of 12 passed after.
- **Not touched**: the rest of the plan's contracts (proof cycles, receipts, revision manifests,
  `RuntimeOfferV1`, `DevelopmentIntentV1`), the capability resolver extraction, the Figma and Context7
  adapters, and the API and managed full-stack starters.

## Reproduce

```
# offline suites (disposable database; see scripts/phase2_db.py)
cd backend && pytest tests/agent tests/unit tests/security

# real-container checks
bash scripts/build_preview_actions_image.sh
bash scripts/build_react_starter_image.sh        # the one step that needs the npm registry
bash scripts/smoke_react_starter.sh              # runs with no network

# connected replay
scripts/vscode_connected_tests.sh tests/vscode/connected/agent.spec.ts \
  tests/vscode/connected/agent-a11y.spec.ts tests/vscode/connected/takeover-demo.spec.ts
```

The live paths (`scripts/demo_browser_repair.py --live --website --record` with `CODESPY_PILOT=notes
CODESPY_FULL_STACK=1`, or `CODESPY_REACT=1` for the React counter app) need the owner's Gemini key and an
unexhausted quota. The demo needs the admission image named in `work/demo-admission-image.id`; if Docker
cleanup removes it, rebuild with `scripts/build_admission_image.py --image-out work/demo-admission-image.id`
(that needs the pinned `python:3.12.12-slim` base and five locked PyPI wheels). Images pinned by id in
`work/*.id` must not be pruned as "dangling".
