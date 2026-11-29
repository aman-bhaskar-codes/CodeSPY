# Precise index lane: SCIP importer (KG-3, importer only)

Status: **partial**. The importer is done and tested against hand-encoded indexes. No indexer is installed or run, nothing was downloaded,
and the lane is not wired into analysis or the image (that needs owner decision O50 and a later phase).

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

## Not done
- No real indexer output: the fixtures are encoded by hand, so compatibility with `scip-typescript` or `scip-python` output is untested.
  Real output may carry fields or symbol shapes the tests do not exercise.
- The acceptance criterion "call-edge precision with SCIP at least the heuristic's on the TypeScript and Python golden fixtures"
  is not measured. It needs real indexes and the KG-8 golden labels.
- No wiring: nothing runs an indexer, stores the index, or calls `merge_scip` when a graph is built; no image change or SBOM entry.
- Only call and type references are imported; term references (fields, variables) and inheritance are not.
