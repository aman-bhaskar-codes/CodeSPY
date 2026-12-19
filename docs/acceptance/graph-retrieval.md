# Graph expansion for hybrid retrieval

Hybrid search accepts an opt-in `expand_graph` flag. The endpoint loads the authorized snapshot’s published graph. The search pins a lexical materialization, requests at most 20 candidates per channel, and preserves up to five leading fused hits. It inspects one hop of resolved imports, calls, and test links to fill at most three remaining slots. The traversal examines up to 24 edges in each direction per seed and excludes stale nodes. Each added excerpt must resolve to a chunk with the same file identity, pinned materialization, and source location. The response labels it with the relationship type and seed rank. Graph-only hits have a zero fusion score. Missing or oversized graphs use the fused results.

## Local benchmark

Run `.venv/bin/python scripts/retrieval_benchmark.py` and repeat with `--expand`. The benchmark covers 30 manually labelled queries across the existing Go, JavaScript, and Java knowledge-graph fixtures. It uses the production static graph builder and traversal helper with an in-memory symbol and lexical ranker. Recall is macro-averaged over eight answerable queries per repository. Two absence queries per repository are checked for an empty candidate set.

| Fixture | Recall@5 baseline → expanded | Recall@8 baseline → expanded | Median ranking time baseline → expanded |
|---|---:|---:|---:|
| Go service | 0.688 → 1.000 | 0.688 → 1.000 | 0.039 → 0.042 ms |
| JavaScript service | 0.875 → 1.000 | 0.875 → 1.000 | 0.021 → 0.023 ms |
| Java service | 1.000 → 1.000 | 1.000 → 1.000 | 0.075 → 0.085 ms |

All six absence queries returned no candidates in both runs. The initial four-seed strategy lowered Java recall@5 to 0.812. The five-seed strategy preserved recall@5 on Java. Java therefore informed tuning and requires replacement with a fresh holdout for a rollout decision.

The timings exclude graph construction, database queries, and model inference. The benchmark does not measure pgvector, authorized production retrieval latency, citation grounding, or workspace overlay accuracy. The endpoint uses an immutable snapshot. Graph expansion remains opt-in.

## PostgreSQL holdout

A fresh Python delivery fixture exercised admission, persisted AST facts, durable lexical index publication, the API database role, and real PostgreSQL hybrid ranking. Source fixtures were parsed statically. Fixture chunks had published production-format receipts, with no dense index or model calls. The same ten queries ran in both modes with eight answerable queries and two absence queries. Recall uses relevant file IDs through their unique paths in this snapshot. Each mode had 30 timed requests after one untimed request per query. Expanded timings include loading and building the published graph.

| Mode | Recall@5 | Recall@8 | Median | p95 | Empty absence queries |
|---|---:|---:|---:|---:|---:|
| Baseline | 85.4% | 85.4% | 166 ms | 304 ms | 2/2 |
| Expanded | 100% | 100% | 290 ms | 420 ms | 2/2 |

Expansion returned seven graph-linked hits across the ten untimed requests. A second run produced the same recall and absence results, with median latency ranging from 166 to 185 ms for baseline and 262 to 290 ms for expansion. This is one small fixture and the benchmark uses file-level relevance. The data does not establish a production latency target.
