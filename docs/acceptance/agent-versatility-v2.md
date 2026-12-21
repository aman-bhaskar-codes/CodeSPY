# Agent versatility, execution plan v2: what is built and what is proven

Status as of 2026-12-21, written from the commits on `feat/git-readiness` after `60b2df2` (nothing here is
pushed). **The IDE is not qualified.** The plan's final milestone (paired live evaluation, a published
matrix) has not been run: the live model was rate limited on every attempt, and the plan's kit folder
(manifest, loader, scenarios, pilots, the 16 native guides) is not on this machine.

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
| 3 Notes pilot | independent live checks (fresh page, blank submit stores nothing, search follow-up) in the New Project spec; clearer repair note | yes | gate tests | not run for this pilot | three runs, none passed: unverified result, step ceiling, then rate limit; main model rate limited |
| 4 Portfolio and design | linked files (CSS, scripts, images, fonts, stylesheet `url()`) fetched from the session's own preview into an exact manifest the browser serves; missing files named and not counted as proof; `viewport` mobile/tablet/desktop and `assert_fits` overflow check; one optional `capture` review picture shown to Gemini behind `AGENT_MODEL_IMAGES=1` | yes | yes, including the real browser image | not run | not run; Gemini has never received a picture |
| 5 Existing projects | repair must see a failing run before its first edit (refused once); review requests route to the read-only route with the review guide | yes | yes (journey tests) | not run | not run |
| 6 Data-heavy | independent concurrency probes: double booking, oversell, repeated transaction; each passes a correct server and catches a racy one | evaluator code | yes | n/a | no example app built or probed |
| 7 Framework runtimes | pinned React starter image (143 packages, exact versions, lockfile rules, inventory), typecheck, test and production build with no network | image and scripts | yes (real image, offline) | no | no |
| 8 Advanced demos | demo-boundary scanner (secrets, real cards, real providers, infrastructure commands, missing demo labels) and a tenant-isolation probe | evaluator code | yes | n/a | no demo built |
| 9 Final qualification | this document | n/a | n/a | specs above re-run once | **not run** |

## Known gaps, stated plainly

- **No live pass.** Across the notes pilot, two of three live runs failed after the gate became stricter
  (the lighter model often skipped the assertion), one hit the 40-step ceiling, and the main model was
  rate limited. The pass rate is unmeasured. Treat the stricter gate as correct but unproven end to end.
- **The React starter is not wired to the agent.** No tool offers the image yet, nothing serves its `dist`
  through the manifest, and the plan's hard refresh, lazy chunk and history-fallback checks are not done.
  The API and combined profiles were not requested and are not built.
- **Evaluator code is not product code.** The race probe, tenant probe and boundary scanner live under
  `backend/evals/` and are not run by the agent. No generated app has been run through them. The boundary
  scanner is static and keyword-based; it can miss an unlisted provider host and can flag a harmless word.
- **Milestone 1 is blocked**, so milestones 3 to 8 have no guide that teaches the agent the practices the
  checks demand (unique transaction ids, minor units, mobile checks, demo labels).
- **Image input is unproven against the real API.** The `inlineData` placement follows Gemini's documented
  format and the adapter test, not a live call. Visual comparison against a reference is not built.
- **Browser tests are occasionally flaky under full-suite load.** Two different real-browser tests each
  failed once in a full run and passed alone and on rerun; the cause is not found.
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
CODESPY_FULL_STACK=1`) need the owner's Gemini key and an unexhausted quota.
