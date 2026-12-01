# ADR 0013: Repository knowledge graph

Status: accepted (owner, 2026-11-29). Evidence:
[knowledge graph baseline](../acceptance/knowledge-graph-baseline.md). Builds on
[ADR 0008](0008-agent-runtime-and-execution-policy.md) (the execution rule) and
[ADR 0010](0010-workbench-and-editor-architecture.md).

## Context

The product's core skill is understanding a codebase from structure. Today the analysis stores a small code property
graph for Python, JavaScript and TypeScript only (at most 1,000 symbols per run), keeps symbols, inheritance, routes
and models for twelve languages as per-file facts that are not queryable as a graph, and builds a file-level
dependency graph for the architecture report. The baseline shows no call edges outside Python and TypeScript, a
near-empty JavaScript symbol set, and a profile too small for real repositories. The coding agent needs one
queryable, evidence-linked model of a repository to answer "how does this work" from structure and cite evidence.

## Decisions

1. **One read model, two stored sources.** No second database or graph engine. The typed read model reads the
   structural analysis's graph tables (published immutably, evidence-linked, but a small profile of three
   languages) and, where there is no structural run, the per-file facts (every language, sharded, no symbol cap).
   Call sites are new per-file facts for Go, Java, Rust and JavaScript; their resolution runs when the graph is
   built, from the facts alone. *Amended 2026-11-29 (owner): the structural tables alone cannot hold a real
   repository, so facts are a second source behind the same read model.*
2. **Static only.** Extraction uses tree-sitter in the existing pinned analysis processes and never executes or
   installs uploaded code. A precise indexer that needs a build may run only inside an execution sandbox tier, as an
   optional lane, never in an analysis tier.
3. **Honest confidence.** Every edge carries a resolution (`resolved`, `ambiguous`, `external`, `unresolved`) and a
   basis (`observed` for syntax facts, `derived` for resolved calls, `inferred` for heuristics such as dynamic
   dispatch guesses).
4. **Bounded queries.** Every graph query runs under budgets (nodes, edges, depth, milliseconds) and returns
   `truncated` with a reason instead of failing.
5. **Published runs are immutable; the workspace is an overlay.** The graph is bound to an analysis run of an
   admitted snapshot. The agent's edits mark affected parts stale and changed files are re-extracted into an
   overlay; the published run is never mutated.
6. **Compact, evidence-bearing tool output.** Tools return compact text with stable ids (`sym:`, `file:`, `feat:`,
   `ev:`), not raw JSON, and every node and edge cites an evidence reference.

## Graph model

Node kinds: `repository`, `package`, `module`, `class`, `interface`, `struct`, `enum`, `trait`, `function`,
`method`, `route`, `data_model`, `config_key`, `test`, `external`, `entrypoint`, `feature`. Edge kinds: `contains`,
`imports`, `calls`, `inherits`, `implements`, `references`, `handles`, `reads_model`, `writes_model`, `configures`,
`tests`, `depends_on`, `enters`, `part_of`. The current kinds map onto these: `module`, `class`, `function` and
`method` stay; `call` and `import` become edges; `AST_CHILD` becomes `contains`; `IMPORTS` stays; `CALLS_CANDIDATE`
becomes `calls` with an `ambiguous` or `inferred` mark.

## Consequences

- The structural profile's caps must grow (or be replaced by a sharded run) before the graph holds a real
  repository; the baseline shows 1,015 symbols in a 83-file Python project against a cap of 1,000.
- JavaScript symbol extraction needs work before JavaScript graphs are useful.
- Call edges for Go, Java and Rust are new extraction work, measured against golden fixtures with stated precision
  and recall; there is no TypeScript fixture yet.
- Existing consumers (traversal route, neighbour reader, MCP tool, feature trace) keep working because the tables do
  not change shape; the new kinds are additive.
- Graph tools are read-only and need a capability in the matrix (SEC-1) and an entry in the execution-boundary and
  security inventories.

## Rejected

- A separate graph database (cost, tenant isolation, a second source of truth).
- Running a language's own build or indexer in the analysis tier (violates the execution rule).
- LLM-extracted graph edges as the primary source (not reproducible, not evidence-linked).
