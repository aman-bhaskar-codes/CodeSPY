# Knowledge graph queries

A read model over a snapshot's latest published analysis run (ADR 0013). It adds no tables: it reads the stored
graph, hides the call and import sites, and answers typed queries under budgets. Evidence is attached to every
node (file and range) and every edge (file, range and the stored evidence record).

## Operations

| Operation | Input | Output | Budget |
|---|---|---|---|
| `search` | text, kinds, limit up to 50 | declarations ranked exact name, prefix, contains, qualified name, path | 50 nodes |
| `symbol` | node id | the node and up to 20 edges each way | 40 edges |
| `neighbors` | id, edge kinds, direction, depth up to 3 | subgraph | 200 nodes, 400 edges, 2,000 visited, 1.5 s |
| `path` | source and target ids, edge kinds | up to three shortest directed paths | depth 8, 2,000 visited |
| `impact` | node id | reverse closure of calls, references, imports and tests, grouped by file, with covering tests | depth 4, 500 nodes |
| `overview` | none | node counts by kind, language and package groups, ten hubs, unresolved call and import rates | fixed |
| `file_outline` | path | the file's declarations with ranges and call counts | 300 symbols |

A query that reaches a budget returns what it has with `truncated: true` and a reason (`nodes`, `edges`, `depth`,
`visited`, `time` or `limit`). An id that names nothing is a 404, not an empty answer. Ids are `mod:{path}` for a
module and `sym:{qualified name}@{path}` for a declaration (percent-encoded so any text round-trips); a redefinition
in the same file gets a `#line` suffix.

Read model: a call site becomes a `calls` edge from the declaration that contains it to each candidate (one candidate
is `resolved` and `derived`; several are `ambiguous` and `inferred`, with the candidate count); an import site becomes
an `imports` edge from its module; the containment tree becomes `contains`. A call or import with no candidate leaves
no edge and is counted in the overview.

## API and access

`GET /api/v1/repositories/{repository_id}/snapshots/{snapshot_id}/graph/{operation}` (`search`, `symbol`,
`neighbors`, `path`, `impact`, `overview`, `outline`), capability `repo_read`, tenant and snapshot checked in the
database before any row is read. A snapshot with no published run answers 404. The route is in the capability
matrix and the security inventory baseline. Migration `0060_kg_indexes` adds exact and prefix name indexes.

## Checks (`backend/tests/knowledge_graph/`)

- ids: round trips (unicode, long, reserved characters) and refused malformed ids;
- every operation on a synthetic graph, truncation by nodes, edges, visited and time, and a 3,000-leaf dense graph;
- every operation over a really published analysis run, evidence ids on edges, another organisation refused, an
  unknown node refused, no published run refused, the name indexes defined and name search index-scoped;
- the HTTP route: 200, filters, 422 for a wrong operation or missing text, 404 for an unknown node.

`backend/tests/knowledge_graph` 24 tests, with `backend/tests/security` 113 in the last run; `openapi.json` and the
generated frontend client regenerated (this also brings in the usage routes added earlier).

## Limits

- The query loads the run's graph into memory (up to 50,000 nodes and 200,000 edges, else it refuses). That fits
  today's small structural profile (at most 1,000 symbols per run); a large repository needs the database-side
  queries planned for the scale phase.
- Only the kinds the stored graph has exist (module, class, function, method, and the three edge kinds). Routes,
  data models, entrypoints, features and inheritance edges arrive with later phases; `feature` is not an operation yet.
- Substring search has no index (`pg_trgm` is not installed): it scans one run's nodes. Exact and prefix lookups use
  the new indexes.
- Path search is directed and the closure caps are fixed; the plan's use of the shared traversal helpers was replaced
  by a small bounded search inside the package.
