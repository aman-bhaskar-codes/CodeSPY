# ADR 0017: Static reverse engineering of native binaries and JavaScript bundles

Status: proposed (R0 of the reverse-engineering slice). Nothing here is implemented yet. Builds on
[ADR 0003](0003-structural-analysis.md), [ADR 0004](0004-ast-facts.md) and [ADR 0009](0009-execution-sandbox-tiers.md) (decision 6).

## Context

Reverse engineering of anything is CodeSPY's core skill. The first targets are native binaries (ELF, PE, Mach-O) and JavaScript
bundles; Android APK and WebAssembly come later. CodeSPY is a hosted, multi-tenant product that analyses hostile uploads, so the
trust model of local tools that drive a person's own disassembler does not transfer. What does transfer is evidence discipline:
every claim points at bytes, and what is not known is said to be unknown.

Today's pipeline assumes text everywhere: strict UTF-8 sources, line-based `SourceRangeV1`, 2 MiB source and fact limits, and
admission that marks any file containing a NUL byte `binary` and therefore ineligible. A binary cannot pass through `FileFactsV1`.

## Decisions

1. **Static analysis only.** A sample is never executed, emulated, loaded or given a network. The analyzer runs in the same offline,
   per-file child-process container pattern as ADR 0004. There is no dynamic-analysis mode in this slice.
2. **Permissive engines only.** LIEF (Apache-2.0) parses ELF, PE and Mach-O; Capstone (BSD) disassembles. Later: wabt, JADX, Apktool,
   source-map parsing, Ghidra headless (a stronger sandbox tier first). Excluded unless the owner decides otherwise: Rizin (LGPL),
   TShark (GPL), angr, and commercial tools.
3. **Pinned, hash-locked wheels.** `lief==1.0.0` (`cp312-abi3` manylinux_2_28, x86_64 and aarch64 wheels exist) and `capstone==5.0.9`
   (`py3-none` manylinux wheels exist). They are added to `pyproject.toml` and `uv.lock` and to `PACKAGES` in
   `scripts/build_analysis_image.py` in step R3, not before. The toolchain hash changes when they do.
4. **New facts contract, not a widened one.** `BinaryFileFactsV1` (sections, symbols, imports, exports, strings, entry points, packer
   indicators, bounded disassembly windows, diagnostics) with the same omit-when-None digest rule. Provenance is a new
   `ByteRegionV1 {file_offset, length, virtual_address?, section?}`; `SourceRangeV1` is untouched. The broker re-reads the admitted
   archive and rejects any region outside the file, any region that is not inside its stated section, duplicate ids, and coverage
   drift. Container output is never trusted.
5. **New storage.** A `binary_facts` adapter and a `binary_file_facts` table (own insert guard, immutable, same fenced transaction as
   the run), so the `ast_file_facts` guard and its 1 MiB text limits are not weakened.
6. **New admission policy v5** (`reverse_engineering`). Recognised magic bytes (ELF, PE, Mach-O, JS bundle by structure) set a
   `language_hint` and bypass the NUL-means-binary rule only for those formats; binary size cap 50 MB at first. Policies v1 to v4
   keep their digests byte for byte (ADR 0004 decision 7).
7. **Strings are redacted before any model sees them.** Extract ASCII, UTF-8 and UTF-16 strings; truncate to 256 characters; replace
   secret patterns with `[REDACTED:pattern]`; keep a hash of every string. Raw sample bytes never go to a model and are not served
   by default; the UI reads redacted representations through a byte-range endpoint.
8. **Unknown is a first-class result.** Packed, stripped or obfuscated samples produce explicit `unknown` observations with the
   indicator that triggered them, never silence.
9. **Retention.** Samples are kept 30 days by default (owner-changeable); the S3 lifecycle rule is owner-operated.
10. **Agent tools (later slice).** Read-only: read a section, search symbols, search strings, disassemble a function, list imports,
    cross-references. A verifier rejects an address outside any section, a symbol that is not in the facts, and an instruction that
    is not at the address; coverage is always reported.
11. **Sandbox tiers.** Tier 1 now: the existing no-network analysis container. Tier 2 (gVisor) before Ghidra. Tier 3 (Firecracker or
    Lambda MicroVMs) is an owner-together production decision (ADR 0009).

## Probes (2026-12-10, PyPI metadata)

| Package | Version | Licence | cp312 Linux wheels |
|---|---|---|---|
| lief | 1.0.0 | Apache-2.0 | `cp312-abi3-manylinux_2_28` x86_64, aarch64 (also macOS arm64 and x86_64) |
| capstone | 5.0.9 | BSD (classifier) | `py3-none-manylinux_2_17` x86_64, aarch64 (also macOS) |

Not yet confirmed from the projects' own repositories: JADX, Apktool and wabt licences (needed only for later slices); Rizin's LGPL
(an exclusion, so a wrong guess costs nothing). Wheel hashes are recorded when `uv lock` runs in R3.

## Fixtures

Tiny ELF, PE and Mach-O files are built by hand from bytes and committed (no third-party binaries), plus a malformed set
(truncated headers, section tables pointing past the end, overlapping sections, a zip named `.elf`).

## Never

Execute, emulate or load a sample; give the analyzer a network; ship AWS calls from this work; serve original bytes by default; embed
GPL or LGPL code; change an existing policy digest.
