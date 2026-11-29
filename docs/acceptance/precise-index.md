# Precise index lane: SCIP importer (KG-3, importer only)

Status: **partial**. The importer is done and tested against hand-encoded indexes and two real `scip-typescript` 0.6.2 indexes (generated once in a
throwaway folder with the owner's permission). Storage, graph-side wiring and the producer code are done; the container image with the indexer was built and the lane verified in it (see Container verification).

## What exists
- `backend/app/analyzers/scip_import.py`
  - `decode_index(bytes)` reads the protobuf wire format directly (no new dependency): tool name and version, documents, occurrences
    (symbol, roles, range) and the document's position encoding. Untrusted input: 64 MiB, 100,000 documents, 5 million occurrences,
    8 KiB strings; every malformed byte raises `ScipFormatError`.
  - `symbol_name(symbol)` takes the last descriptor of a global symbol (method `().`, type `#`); local symbols are ignored.
  - `merge_scip(graph, index, sources)` adds `calls` (function or method) and `references` (class-like) edges, `resolution=resolved`,
    `basis=observed`, `properties.provider="scip:<tool>"`. A precise call replaces the heuristic call edges for the same callee name
    on the same line of the same caller, so the precise answer wins. Evidence ranges get real byte offsets from the file bytes you pass
    (UTF-8, UTF-16 and UTF-32 columns are converted). Occurrences whose definition is outside the repository, whose declaration the graph lacks,
    or whose file bytes were not supplied are counted in the report and skipped; nothing is invented.
- `backend/tests/knowledge_graph/test_scip_import.py` (16 tests): a small protobuf encoder written from the wire-format rules, with the
  specification bytes checked; decoding; eight malformed-input cases; symbol parsing; an ambiguous JavaScript call (two `helper` functions)
  made `resolved` and `observed` to the right one; foreign and unknown symbols adding nothing; a name mismatch skipped; type references;
  UTF-16 columns with an emoji converted to the correct byte offsets.

## Precision measured (second real fixture)
`evals/kg/scip/scip-typescript-hard/` (five TypeScript files, one real `scip-typescript` 0.6.2 index) has same-named `save` and `speak`
methods on two classes called through typed parameters, and a renamed re-export (`format as fmt`). Eight true function and method calls,
labelled by reading the sources (agent-authored, not independently validated):

| | Precision | Recall |
|---|---|---|
| Heuristic | 0.64 | 0.88 |
| With SCIP | 1.00 | 1.00 |

The heuristic left four method calls ambiguous between both classes (half wrong) and missed the `fmt` alias; SCIP resolved all eight and every
edge became `resolved`/`observed`. This meets the TypeScript half of the acceptance criterion on a small hand-built case; it says little about
real projects, and the Python half (`scip-python`) is not tested.

## Wiring done (owner decision O50: TypeScript lane yes)
- Migration `0061_precise_edges`: `precise_edges`, one immutable row per (organisation, snapshot, tool, index sha256), at most 50,000 edges and
  32 MiB, tenant-scoped foreign key to the snapshot, insert/select grants only, and a trigger refusing update and delete.
- `KnowledgeGraphService.import_scip(ctx, repo, snapshot, index_bytes, sources)` parses the index under bounds, computes edges against the
  snapshot's own graph and stores them; the same index again stores nothing; another organisation is refused. It is a service call, not an HTTP route
  (no new route, so the capability matrix and inventory are unchanged).
- Every graph built for that snapshot (structural or facts) applies the newest stored edges per tool, so precise calls replace heuristic ones in all
  queries and agent tools. The test publishes a JavaScript project, shows the call as `ambiguous` before, imports a hand-encoded index, and shows it
  `resolved`/`observed` after, and checks that update is refused by the immutability trigger.
- The SCIP fixtures moved to `evals/kg/scip/` because the quality gate reads every folder under `evals/kg/fixtures/` (adding them there broke it; fixed).

## Producer (built, container not built)
- `tools/scip-typescript/`: `package.json` pinning `@sourcegraph/scip-typescript` 0.6.2 and a lockfile of 28 packages with integrity hashes (22 MIT, 6 Apache-2.0 or a combination with BSD-3-Clause). The image installs it with `npm ci --ignore-scripts` (Dockerfile step and build-script copy added), so the toolchain hash now covers it.
- `app/analyzers/scip_index.py`: writes the admitted JavaScript and TypeScript units (from `AdmittedSourceReader`, so hashes, path rules and eligibility are already enforced) to a fresh directory, adds a fixed `tsconfig.json`, and runs the indexer with a fixed argument list, no shell, a scrubbed environment, no stdin, a timeout and output bounds. Unsafe paths and `node_modules` are refused. It is on the process allowlist and the security inventory baseline (reviewed).
- Entrypoint command `scip` and `DockerAnalysisRunner.index_scip`: the same container controls as analysis (no network, read-only root, non-root, 1 GiB, 64 pids), the output hash check and capability probe; the raw index is returned through the existing export path.
- `ScipLane` (`services/knowledge_graph/scip_lane.py`), called by `AstFactsOperation` after the facts are published: runs the indexer, then `import_scip`. It is best effort and returns only fixed reasons; a failing indexer, missing TypeScript, or a lapsed principal leaves the heuristic graph untouched. Off unless `CODESPY_SCIP_LANE=1` in `scripts/phase2_local.py`.
- Tests: the driver (bounds, unsafe paths, and a real run of the pinned indexer when `npm ci` has been done, reproducing precision 1.00/1.00); the lane through a real `AstFactsOperation` on PostgreSQL (precise after the job; the job still succeeds when the indexer fails).

## Container verification (2026-11-30)
`scripts/build_analysis_image.py` built the analysis image (toolchain `92f2a9ab...d68c`, 111 MB) with the pinned indexer; it pulled the two pinned base images and the locked pip and npm packages. `DockerAnalysisRunner.qualify_analysis()` passed on it. `scripts/verify_scip_lane.py --image-file work/img/analysis-scip.iid` then ran `index_scip` in the container (no network, read-only root, non-root, 1 GiB) on the five-file TypeScript fixture: tool `scip-typescript` 0.6.2, five documents, and call precision/recall 1.00/1.00 against 0.64/0.88 for the heuristic. No analysis containers were left behind. This checks the Dockerfile step, the `scip` entrypoint command, the runner path and the output hash check together.

## Not done
- The lane is wired only in the local worker script, behind a flag. The broker database role's grants for the graph reads the lane performs (repositories, memberships, grants) were not verified; tests use the owner role.
- Only `scip-typescript` output was checked, on a 3-file fixture; `scip-python` and other indexers are untested.
- Qualification for the new toolchain hash is only the built-in smoke fixture (passed); a formal re-run of any recorded qualification elsewhere was not done.
- Only call and type references are imported; term references (fields, variables) and inheritance are not.

## Found on real output
- SCIP marks import lines like ordinary references, so a module-level occurrence is kept only where the graph already saw a call on that line;
  otherwise an import would have become a false call edge from the module (fixed, tested).
- Real symbols look like `scip-typescript npm . . a/`one.ts`/helper().` (package and version are `.`), and files declare UTF-16 columns.
