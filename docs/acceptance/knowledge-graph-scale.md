# Knowledge graph at scale (KG-9)

Status: **partial**. The graph is fast and tenant-safe up to 20,000 files. It is not built for 100,000 files; a size guard now refuses
larger graphs with a clear error instead of running out of memory.

## Method
`scripts/gen_large_repo.py` generates a deterministic synthetic JavaScript repository (packages of 50 files, five functions per file,
`require` links inside and across packages, an Express route every tenth file). `scripts/kg_scale.py N` extracts facts in process, builds
the facts graph and times each operation (p50/p95 over the given number of queries). Run on the owner's laptop; numbers are indicative.

```bash
PYTHONPATH=backend uv run --frozen --all-packages --all-groups python scripts/kg_scale.py 10000 --queries 50
```

## Results
| Files | Nodes | Edges | Extract | Build | Peak RSS | search p95 | neighbors p95 | impact p95 | repo_map p95 |
|---|---|---|---|---|---|---|---|---|---|
| 10,000 | 61,202 | 251,093 | 9.2 s | 6.4 s | 1.5 GB | 19 ms | <1 ms | <1 ms | 386 ms |
| 20,000 | 122,402 | 501,809 | 18.4 s | 17.9 s | 1.5 GB* | 109 ms | <1 ms | 3.5 ms | 1,042 ms |

Targets (p95): search 150 ms, neighbors 300 ms, impact 1 s, repo map 2 s. All met at both sizes.
Extraction costs about 0.9 ms per file, so 100,000 files extract in about 90 s in process (container start-up not included).
\* the peak is process-wide and was measured in a run that also held the 10k data; treat memory as about 1.5 GB per 10,000 files up to this size.

## Defects found and fixed
- **Quadratic build.** Resolving calls scanned every file to find a directory's files, and import linking rebuilt a set per edge.
  10,000 files took 159 s; now 6.4 s with identical nodes and edges (`call_resolution.py` directory index, `facts_source.py` path set).
- **Linear search.** Search scanned every node. It now uses a lazily built lower-cased name index (exact, then sorted-prefix lookup);
  only the looser contains/qualified/path matches scan, and only when fewer results than the limit were found.
- **Repo map.** The file graph's weighted edges are computed once per graph; PageRank stops at tolerance 1e-7.

## Limits and guard
- Facts-built graphs hold at most 20,000 files (`MAX_LOAD_FILES`); structural graphs keep their 50,000 node / 200,000 edge limits.
  Beyond that the route answers `413 graph too large to query` and the agent tools return `graph_too_large` with advice to use grep and read_file.
- Remaining scale work, not done: a slimmer or database-side representation (the pydantic read model is the memory cost), and
  repo map cost growth beyond 20,000 files (about 5 s extrapolated at 100,000).
- Not measured: a real container extraction of 100,000 files, and concurrent sessions sharing memory.

## Tenancy
`test_a_second_organisation_is_refused_on_every_operation_and_source` asks all ten operations on `auto`, `structural` and `facts`
as a second organisation and expects a scope refusal each time, while the owning organisation still reads the data. Together with the
earlier route, overlay and tool tests this covers every graph route and tool. The SEC-0 inventory baseline is unchanged
(`security_inventory.py --check` passes).

## KG-3 (SCIP precise-index lane)
Not started: it needs owner decision O50 (adding indexers to the analysis image, which means downloading tools). A SCIP importer
could be built and tested against a hand-encoded fixture without downloads if wanted.
