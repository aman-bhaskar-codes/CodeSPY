# Symbols and calls for more languages

Call sites are now extracted for Go, Java, Rust and JavaScript (also TypeScript and JSX files through the same
reader), resolved to the declarations they may reach, and served through the knowledge graph read model
([queries](knowledge-graph-queries.md)). Static analysis only: nothing runs or loads the code it reads.

## What was added

- **Per-file facts** carry `calls` (callee, receiver, argument count, caller, range) for those languages. Facts stored
  before this existed keep their digests (the empty field is left out of the digest). A file keeps at most 2,000 call
  sites; more mark the file's facts truncated.
- **JavaScript `require`** now records what it binds (`const db = require(...)`, `const { a: b } = require(...)`), so a
  call such as `db.find()` can be followed to the file it came from.
- **Call resolution** (`analyzers/graph/call_resolution.py`), best rule first: a name in the same file or package; a
  named or aliased import; a receiver that is an imported module or package; a receiver that is a type declared in the
  repository; otherwise the method name alone (one candidate is `resolved` with basis `inferred`, two to five are
  `ambiguous`, more are `unresolved` with reason `too_many_candidates`); calls into code the repository does not
  contain are `external`, and Go builtins are `external` (`builtin`).
- **Graph from facts** (`services/knowledge_graph/facts_source.py`): modules, packages, declarations, `contains`,
  `imports` (to files, packages and external modules), `inherits` and `implements` (by name), and `calls`. A snapshot
  with no structural run is served from this graph; `?source=facts|structural|auto` chooses (`auto` prefers the
  structural run). Results say which source answered.

## Measured on the pinned corpus (this machine, facts and resolution only)

| Repository (language) | Call sites | Resolved | of which inferred | Ambiguous | External | Unresolved | Resolve time |
|---|---|---|---|---|---|---|---|
| gin-gonic/gin (Go) | 8,868 | 2,664 | 1,125 | 1,178 | 3,699 | 1,327 | 0.11 s |
| spring-petclinic (Java) | 1,705 | 363 | 305 | 23 | 410 | 909 | 0.02 s |
| dtolnay/anyhow (Rust) | 776 | 408 | 192 | 88 | 128 | 152 | 0.01 s |
| expressjs/express (JavaScript) | 12,054 | 444 | 118 | 5 | 1,775 | 9,830 | 0.24 s |

Reading the numbers: a quarter to a half of the calls resolve to a declaration, and most of the rest are external or
reach a library method. "Unresolved, not found" mostly means the method name is defined nowhere in the repository
(a library's method on a local variable), so it is honest but pessimistic. Express's 9,830 unresolved calls are
dominated by its own test suite chaining library calls. Of the resolved Go calls, 42 % rest on method-name
uniqueness only (basis `inferred`).

## Not done, with the plan

- **Precision and recall are not measured.** The accuracy targets need hand-checked golden fixtures (the quality
  phase); until then these counts say how many calls resolve, not how many resolve correctly. The first fixture set
  needs the owner's TypeScript repository and licence checks (see the baseline document).
- **Python and TypeScript call sites in facts** are not extracted; those languages keep their calls in the
  structural analysis (small profile). A Python-only repository served from facts has `contains`, `imports` and
  inheritance but no calls.
- **Receiver types** are not modelled (a call on a variable resolves by method name), nor reflection, dynamic
  dispatch or dependency injection.
- **Framework edges** (`handles`, `enters`: Flask, Django, Spring, net/http, Gin, Axum, Next.js) are not added.
- The facts graph is built per query from stored facts and held in memory (up to 50,000 files); a large repository
  needs the scale phase.

## Checks

`backend/tests/ast_facts/test_call_sites.py` (calls, callers, caps, digests, unparseable input),
`test_call_resolution.py` (each rule, ambiguity, the candidate cap, determinism),
`backend/tests/knowledge_graph/test_facts_source.py` and `test_service.py` (the graph from facts, search, impact,
inheritance, a snapshot with only facts, source selection, the route). Re-measure with
`PYTHONPATH=backend python scripts/kg_calls_baseline.py` (local corpus zips, no network).

A new test helper (`backend/tests/usage_cleanup.py`) empties the usage ledger in four migration-downgrade tests that
the ledger's own downgrade guard now stops first; it is test-only.
