# Binary analysis (ADR 0017): acceptance record

Status at R5 (2026-12-10). Local commits only.

## What exists and was verified
| Step | What | Evidence |
|---|---|---|
| R1 | `BinaryFileFactsV1` contracts, byte-region provenance, broker validator | `tests/phase3/unit/test_binary_contracts.py` (14) |
| R2 | Admission policy V5 (ELF, PE, Mach-O by magic bytes, 50 MB cap); V1-V4 digests pinned | `tests/phase4/unit/test_admission_policy_v5.py` |
| R3 | LIEF 1.0.0 + Capstone 5.0.9 extractors, per-file child process | `tests/phase3/unit/test_binary_extract.py` (20) |
| R4 | `binary_facts` adapter, `binary_file_facts` table (migration 0063), fenced publication, read API | `tests/ast_facts/test_binary_facts_publication.py` on PostgreSQL 16 (7) |
| R5 | Deterministic report: overview, layout, imports and exports, strings, protections, unknowns, coverage; Markdown; `GET .../binary-facts/report[/markdown]` | `tests/phase3/unit/test_binary_report.py` (8) and the publication test |

## Report rules
- Every statement is an observation, derivation, inference or unknown with a template code and scalar parameters. An observation without evidence is refused.
- Evidence points at byte regions (file offset and length, section index), never at text lines.
- The report never contains string text or sample bytes; strings appear only as counts and category counts.
- Capability lines ("imports names associated with network") are derivations from imported names, labelled as hints.
- Unknowns are listed per file: hardening flags (NX, PIE, RELRO, canary, ASLR, DEP, signing) are **not extracted yet**, stripped files, packed contents, and the partial disassembly.

## Not done, and limits
- Docker analysis image with LIEF and Capstone has not been built; the container path is untested.
- The upload API defaults to admission policy V1, so binaries are not accepted in the product until that is chosen.
- Hardening flags are unknown, not "no". Mach-O fixtures lack an entry command, so no disassembly window for them. Fat Mach-O describes slice 0 only.
- No corpus floors yet: only hand-built fixtures, no real-world binaries (a decision for the owner, since it means downloading samples).
- R6 (UI) is minimal: a "Binary analysis" view (opened from the activity bar, requests nothing until opened) with the file picker, per-part tables (sections, imports, exports, redacted strings, disassembly windows, packing, diagnostics) with "Load more", byte regions in hex, and the Markdown report. Verified by `frontend/src/features/binary/BinaryWorkbench.test.tsx` (5) and the full vitest run (450). **Not done:** a hex viewer (needs a byte-range endpoint serving redacted representations only), virtualised lists (`@tanstack/react-virtual` is not installed; a new dependency needs your go-ahead), the Monaco-based views, axe and Playwright checks, and a screenshot check in a browser.
- R7 (agent tools): seven read-class tools (`binary_files`, `binary_sections`, `binary_imports`, `binary_symbols`, `binary_strings`, `binary_disassemble`, `binary_verify`) over a `BinaryFactsPort`, offered with `tools_for_mode(..., binary=True)`; results cite `byte_range` evidence, strings are the redacted ones. `binary_verify` is backed by `analyzers/binary/verify.py`: a claim (address in section, symbol at address, instruction at address, import, string hash) is confirmed, refuted or unknown, and absence in a partial, stripped or capped file is unknown, not refuted. Verified by `backend/tests/agent/tools/test_binary_tools.py` (7). Wiring: `BoundBinaryFacts` (`services/binary_agent_port.py`) reads the latest published run through `binary_reads.facts` (tenant-scoped, at most 100 files, cached per run); `AgentDeps.binary_facts` and `AGENT_BINARY_FACTS=1` (off by default, like the graph) make the runner offer the tools, and they survive the plan-to-act switch. Verified on PostgreSQL 16 in `test_binary_facts_publication.py` (empty before publication, tools read published facts, another snapshot sees nothing). **Not done:** a system-prompt section for binary work, a dedicated investigation mode with an automatic post-hoc check of the model's final claims, and scripted-model end-to-end tests.
- R8 (JS bundles) is wired end to end through the same `binary_facts` adapter. Admission V5 gives JavaScript under `dist/` or `build/` (not under `node_modules`, `vendor`, `.git`) the hint `js_bundle` and the 50 MB limit; V1-V4 still reject it as `generated_dependency` (checked in `test_admission_policy_v5.py`). `analyze_binaries` also reads bundles as verified bytes and extracts `BundleFactsV1` (bundler signature, minification, source map: none, external name, or inline with its original source list, capability hints, host names; each with a byte region, capped lists, no script text). The broker re-checks size, sha256, regions in the file, and that each host's bytes spell it; coverage counts binaries plus bundles. Migration 0064 adds the immutable, fenced `bundle_file_facts` table (the guard requires the `binary_facts` adapter; downgrade refused with history); `BinaryFactsFinalizer` publishes both kinds in one transaction. Routes: `GET .../bundle-facts` and `.../bundle-facts/files/{file_id}`. Verified on PostgreSQL 16 (`test_binary_facts_publication.py`, 9 tests) and by `test_bundle_extract.py` (7). **Not done:** a bundle report, UI, and agent tools; module-level facts (imports, routes, IPC channels); fetching external source maps (never done); `.map` files and bundles outside `dist/`/`build/` are not recognised; the Docker image path; the upload API still defaults to policy V1.
