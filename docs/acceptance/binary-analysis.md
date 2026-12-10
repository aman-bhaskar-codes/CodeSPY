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
- JS bundles (R8) and agent tools (R7) are not started.
