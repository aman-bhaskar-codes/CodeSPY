# Agent graph tools

The coding agent can ask the repository's knowledge graph ([queries](knowledge-graph-queries.md)) instead of reading
files at random. Seven read-only tools, all read class (never asked about, never run in parallel with edits):

| Tool | Answers | Arguments |
|---|---|---|
| `arch_overview` | languages, largest packages, most connected declarations, unresolved call and import rates | none |
| `kg_search` | where a declaration is defined, with its id | `query`, `kinds?`, `limit` up to 30 |
| `kg_symbol` | a declaration's location, container, top 10 callers and callees, the tests that call it | `id` |
| `kg_neighbors` | an indented tree of calls, imports, containment around a declaration | `id`, `edge_kinds?`, `direction`, `depth` up to 3 |
| `kg_path` | up to three shortest call chains between two declarations, each hop with file:line | `source`, `target`, `edge_kinds?` |
| `kg_impact` | what depends on a declaration, grouped by file, with the tests reaching it | `id` |
| `evidence_get` | the analysis, basis, coverage, limits and source range behind a graph fact | `ev-<uuid>` or `path:start-end` |

Output is compact text capped at 8 KB (with how to narrow when cut). Every line names a file and line the model can
cite and a stable id; edges carry a mark: `?` several candidates, `~` guessed from the name alone, `↗` outside the
repository. Results say whether they came from the structural analysis or from the file facts. Secrets are redacted as
for every tool. A snapshot with no analysis, an unknown id and a missing graph are results with a stated next step,
never crashes.

## How it is wired

- `KnowledgeGraphPort` and `ToolContext.graph`; `BoundGraph` binds one session's tenant, repository and snapshot,
  builds the graph once per turn, and reads stored evidence scoped to the snapshot.
- The runner offers the tools, and the new prompt `coding_agent/v3` (v2 plus a short "Understanding structure"
  section, pinned by digest; v2 is unchanged), only when a graph is wired. Without one a session is exactly as before.
- The hosted runtime wires it when `AGENT_KNOWLEDGE_GRAPH=1`. **It is off by default** until the owner's live
  comparison shows it helps. The local demo runtime does not wire it.
- Tool descriptions are tested: each states its purpose, when to use it instead of grep or read_file, what its
  arguments mean and its limits.

## Checks

`backend/tests/agent/tools/test_kg_tools.py` (each tool's output over a fixture graph, the 8 KB cap, failures,
evidence lookup, the descriptions, offered only with a graph), `backend/tests/agent/journey/test_graph_tools.py` (a whole
session: the tools and v3 prompt offered, both calls auto-approved with no approval event, results in the model's next
request; the v3 digest; a session without a graph unchanged). `backend/tests/agent`, `knowledge_graph` and `security`:
720 passed, 88 skipped (the Docker sandbox cases).

## Not done

- **The evaluation.** The plan asks for ten structure tasks in the agent evaluation harness and a with/without
  comparison of accuracy and tokens. The harness grades edits against workspace checks and has no question-and-answer
  task kind, so this needs the harness extended first; the owner's live run is the real test.
- `kg_feature` (no feature catalogue yet) and the architecture report's top statements in `arch_overview`.
- The graph is the base snapshot's; files the agent changes in the session are not marked stale yet (the overlay phase).
- The explorer subagent does not get the graph tools.
