# Workflow routing evaluation

The offline evaluation contains 20 development and 20 held-out synthetic CodeSPY requests, with four examples per
route in each split. Route labels describe
the requested workflow. The agent's existing policy continues to control edits and commands.

From the repository root, run:

```sh
python backend/evals/agent/workflow_routing.py /path/to/predictions.json
python backend/evals/agent/workflow_routing.py --split heldout --export-requests
python backend/evals/agent/workflow_routing.py --split heldout /path/to/heldout-predictions.json
```

Supply a JSON object mapping every case ID in the selected split to a route string or a record with
`route` and numeric `confidence` from 0 to 1.
The scorer reports agreement by route and lists mismatches. An incorrect Improve suggestion returns exit status 1.
Missing cases, unknown cases, and invalid labels return exit status 2.
The held-out export contains opaque case IDs and request text. Use the development set for tuning and keep the
held-out labels out of the model inputs.

## Optional Jev evaluation

Install the optional `typesafe-sdk` in a separate evaluation environment and provide `TYPESAFE_API_KEY` there.
Set `JEV_MODEL` to the specific model ID to evaluate. The collection command sends the selected synthetic requests
to TypeSafe and makes one billable API attempt per example, up to 20 per split. Run it from the repository root.

```sh
python backend/evals/agent/workflow_routing.py --split heldout --collect-jev "$JEV_MODEL" > heldout-predictions.json
python backend/evals/agent/workflow_routing.py --split heldout heldout-predictions.json
```

Collection stops on the first provider error or invalid route and writes the JSON only after a complete run.
See the [TypeSafe Python client reference](https://docs.typesafe.ai/sdk/python/api/clients/sync).

To explore deferral, score the development predictions with `--confidence-threshold` and a value from 0 to 1.
The report shows how many suggestions would be retained at or above that value and how many incorrect Improve
suggestions would remain. The raw incorrect-Improve exit check still includes deferred suggestions. Choose any
threshold on development data before measuring it on the held-out split.

## Verified

- Replaying the expected labels returned 20 of 20 with exit status 0.
- Routing the explicitly read-only request to Improve returned 19 of 20 with exit status 1.
- Omitting that request returned exit status 2.
- Ruff lint and formatting checks passed.
- The held-out export contained request text and case IDs. The scorer rejected development predictions submitted
  against the held-out split. A correct held-out replay scored 20 of 20, and changing a read-only case to Improve
  returned exit status 1.
- A mock SDK verified collection for all 20 held-out examples and rejection of an unknown route without partial output.
- A mock SDK verified that collection retains confidence. A synthetic threshold replay deferred the injected
  low-confidence Improve error and retained 19 of 20 suggestions. The raw score still returned exit status 1.
  Legacy string predictions still score, and invalid confidence values are rejected.

## Worker shadow observation

The local durable worker accepts an optional async workflow classifier through runtime composition. For a message
wakeup it passes the user-message text to the classifier and allows up to 500 ms for a suggestion. It records the
route, confidence, and existing session mode. Dispatch, permissions, and approvals use the existing runner.
Approval wakeups bypass classification. The default worker composition has shadow observation off.

Set `AGENT_ROUTING_SHADOW=local` on the local agent worker to enable the credential-free rules baseline.
It makes no provider requests. It emits route labels with `confidence=unscored`.
To collect and score its held-out predictions from the repository root:

```sh
PYTHONPATH=backend python -m evals.agent.workflow_routing --split heldout --collect-local > heldout-local.json
PYTHONPATH=backend python -m evals.agent.workflow_routing --split heldout heldout-local.json
```

The baseline agreed on 20 of 20 development and 18 of 20 held-out requests, with zero incorrect Improve
suggestions in either split. It suggested clarification for two held-out requests labeled Reverse Engineer
and Improve.

Ten PostgreSQL delivery and shadow checks passed. The shadow cases exercised an Improve suggestion in plan mode,
a classifier failure, a timeout, and the local baseline. Each turn finished, and the observer logs contained no request text.
The split-process HTTP smoke test also passed with the default worker.

## Pending

Live Jev accuracy and confidence calibration remain unmeasured. The local classifier is a rules baseline.

## Local routing during execution

The local durable worker uses the built-in classifier during tool dispatch by default. Set
`AGENT_WORKFLOW_ROUTING=off` to disable it or `AGENT_WORKFLOW_ROUTING=local` to enable it explicitly.
Evidence lookups, reverse-engineering requests, and explicit read-only turns receive a read-only tool set.
A request that combines evidence and a change with unclear scope receives the Clarify catalogue.
Clarify and Preview currently offer no tools. Preview inspection requires a preview adapter.
Improve uses the session mode catalogue and the existing approval policy. The runner logs the selected
workflow and offered tool IDs when preparing a model request. The classifier cannot change the session
mode or approve an action.

Five PostgreSQL tests passed. The execution test used a scripted model in an Act session and verified that an
evidence lookup could read a file but could not edit or run a command. The next explicit Improve request proposed
a patch and waited for approval. The route decision itself runs locally with no API, key, or hosted service.
The selected model used to answer the turn is configured separately.

The split-process HTTP smoke test also passed with default routing enabled. A source question in an Act session
used read tools and finished without requesting approval or writing a workspace revision. The next request
proposed a patch, waited for approval, and the API read the edited file from the shared workspace.

The built-in catalogue passed 85 focused tests and six journey tests using isolated local
PostgreSQL. An ambiguous Act request received an empty catalogue and its attempted command
was rejected. The HTTP and Docker Improve journey used a mocked Gemini transport and
verified that the patch and command each waited for approval before the command succeeded
against the edited repository. The disposable test stack was removed after verification.

## Scoped MCP evidence reads

Set `AGENT_MCP_EVIDENCE=1` and `AGENT_WORKFLOW_ROUTING=local` on the worker to offer
`mcp_get_evidence` during Evidence Lookup and Reverse Engineer turns. The model supplies an evidence
ID. The worker binds the repository, snapshot, and principal from the session and checks current
access before opening the workspace and before model and tool steps. The connector runs CodeSPY's
existing MCP server through the pinned SDK over in-memory streams. It checks the advertised schema
and returns published evidence metadata with a source reference when a line range is available.
The recorded metadata retains the server's source-support label.

Seven isolated PostgreSQL journey tests passed, including a worker read of real published fixture
evidence, rejection of an unknown evidence ID and a model-supplied snapshot, receipt reuse after a
simulated worker failure, and repository revocation before a subsequent turn. The MCP and routing
test run passed 94 tests, including missing and changed tool schemas, malformed results, and timeout
cancellation. Ruff and mypy passed on the changed production modules. No provider or cloud calls
were required. External MCP servers and hosted worker setup remain pending.

## Session preview observation

The Preview Check route can offer `inspect_session_preview` when the request names one port,
for example `Check the preview on port 3000`. Configuration requires
`AGENT_WORKFLOW_ROUTING=local`, `AGENT_SANDBOX_MODE=dev_container`, and
`AGENT_PREVIEW_BROWSER_IMAGE` set to a trusted, already-built local image. The image recipe
is `docker/preview-browser/Dockerfile`. Runtime uses `--pull=never`.

The worker checks repository and session ownership and uses the same session-specific
Unix-socket bridge as the preview gateway. This internal call does not mint a public preview
link. It reads the root document with one GET, refuses redirects and compressed responses,
and bounds accepted HTML to 64 KiB. The model cannot supply a URL, path, headers, or port.
The browser container receives only the document. It uses a fresh profile, no network, a
read-only root, no host mounts, and scripting restrictions. Results contain DOM text and
an input digest. The tool covers initial HTML. JavaScript-rendered content, subresources,
arbitrary navigation, and screenshots remain outside this capability.

The local worker journey used real PostgreSQL, a real dev container and port bridge, and a
fixture renderer. It verified scoped HTML retrieval, rejection of a model-selected port,
and the one-tool catalogue. The existing preview gateway container test passed. The browser
contract was checked with a simulated subprocess. Live Chromium verification requires the
local browser image. The opt-in test uses `CODESPY_PREVIEW_BROWSER_TEST_IMAGE` when available.

## Workbench routing and approval replay

The worker emits a `workflow.routed` event before inference when it has a selected
route and the effective catalogue differs from the last recorded catalogue for that
turn. The event carries the workflow, mode, tool IDs and sources. It uses the existing
encrypted event stream and lease fencing. The Agent timeline groups the tools by source,
updates one row per turn and links source-range results to the editor. Approval controls
continue to use the existing approval events and API.

Chrome passed the routing journey with the real workbench, local API, durable
PostgreSQL worker, scripted model and in-memory test sandbox. A lookup and read-only
explanation produced source links. Reloading a pending Improve turn restored the
catalogue and patch approval. The patch was still pending after reload. The test then
approved the patch and the command separately and verified the edited file.
The connected fixture can use `scripts/agent_local.py --durable-fixture` with an owned
database and `CODESPY_ROUTING_E2E=1` in the Chrome test environment.

The workbench journey used simulated command execution. The Docker Improve, scoped
MCP, fixture-rendered preview and pinned Prettier paths have separate local acceptance
evidence. The single-session journey with the real isolated Chromium renderer and
extension host is still pending. Live provider and hosted rollout were outside the run.

The combined worker regression now uses one session and one real dev container for
fixture-rendered preview and Improve. It checks the preview result, rejects a
model-supplied port, waits for separate patch and command approvals, and runs a
Python assertion against the edited workspace. Nine isolated routing journey tests
passed. The Chromium image is still required to qualify the live renderer.

The combined journey also verified Evidence Lookup and Reverse Engineer before
Preview Check and Improve in the same Act session and dev container. Both source
turns returned file provenance and received a catalogue without edit or command
tools. All four Docker journey tests passed with the existing sandbox image.

### Live isolated Chromium verification

The local ARM64 image `codespy-preview-browser:local` was built from the checked-in
recipe with Debian Chromium 156.0.8078.149. Three tests passed using the real image.
The browser returned the fixture DOM without executing its script, the session
preview gateway passed its grant checks, and the durable worker completed Evidence
Lookup, Reverse Engineer, real Preview Check, and approval-gated Improve in one
session with a real dev container. The disposable database and containers were
removed. The local image was retained for reuse. The combined Chrome workbench
journey with an extension action in the same session remains open.

### Combined workbench acceptance

The connected Chrome test passed with one durable worker session and one real
dev container. It verified source-linked Evidence Lookup and Reverse Engineer,
real network-isolated Chromium inspection, approval replay after workbench reload,
separate patch and command approvals, and Prettier 12.4.0 formatting saved to the
same workspace. The fixture installed the cached VSIX after checking its curated
SHA-256 and ran three Python assertions through the approved command. The
disposable stack was removed. No paid services were used.
