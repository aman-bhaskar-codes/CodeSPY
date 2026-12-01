# Knowledge graph baseline

What the analysis produces today for a repository, per language, measured on a pinned public corpus, so the
knowledge graph work has numbers to improve on. Static analysis only; nothing here runs a repository's code.

## What is stored today

- **Code property graph** (`cpg_nodes`, `cpg_edges`): node kinds `module`, `class`, `function`, `method`, `call`,
  `import`; edge kinds `AST_CHILD`, `IMPORTS`, `CALLS_CANDIDATE`. Written only by the structural analysis, which
  covers Python, JavaScript and TypeScript and is bounded to a small profile (at most 1,000 symbols, 2,000
  resolutions and 256 routes per run).
- **Per-file facts** for 12 languages and package manifests: symbols (with container, bases, implemented
  interfaces, decorators and signature), imports, exports, routes, data models and configuration.
- **Dependency graph** in the architecture report: file, package and external nodes; one edge per import with a
  resolution of `resolved`, `ambiguous`, `external` or `unresolved`, for all 13 languages that have a resolver.
- Readers of the graph tables: the traversal API route, the `graph_neighbors` MCP tool, the neighbour reader and the
  feature trace.

## Coverage by language

`yes` = implemented and measured on the corpus, `partial` = implemented with a known limit, `no` = absent.

| Language | Parse | Symbols | Imports resolved | Calls | Inheritance data | Routes | Models | Tests |
|---|---|---|---|---|---|---|---|---|
| Python | yes | yes (facts and structural) | yes | candidates (structural, small profile) | in facts (`bases`) | Flask, FastAPI | Django, SQLAlchemy | by path rule |
| JavaScript, TypeScript | yes | partial (see below) | yes | candidates (structural, small profile) | in facts | Express | no | by path rule |
| Go | yes | yes (facts) | yes | no | embedded types in facts | gin, echo, chi, fiber, mux | no | by path rule |
| Java | yes | yes (facts) | yes | no | in facts | Spring | JPA | by path rule |
| Rust | yes | yes (facts) | yes | no | in facts | no | no | by path rule |
| C, C++ | yes | yes (facts) | includes | no | in facts | no | no | by path rule |
| Ruby, PHP | yes | yes (facts) | yes | no | in facts | no | no | by path rule |
| Swift | yes | yes (facts) | partial (resolves no import inside the corpus repository) | no | in facts | no | no | by path rule |

Call edges exist only for Python, JavaScript and TypeScript, and only inside the small structural profile. Symbols,
inheritance and routes outside those languages exist as per-file facts and are not in the graph tables.

## Baseline numbers

Pinned commits from `evals/ast/corpus.json`, measured in one process on a laptop: facts for every eligible file (the
production 128-file cap is not applied), then the dependency graph and report. Parse times are from the
2026-11-12 benchmark file; graph and report times from this run.

| Repository (language) | Eligible files | Symbols | Imports | Routes | Models | Parse s | Graph and report s |
|---|---|---|---|---|---|---|---|
| pallets/flask (Python) | 83 | 1,015 | 623 | 40 | 0 | 0.37 | 0.08 |
| expressjs/express (JavaScript) | 142 | 55 | 405 | 0 | 0 | 0.24 | 0.02 |
| gin-gonic/gin (Go) | 99 | 2,019 | 521 | 13 | 0 | 0.62 | 0.05 |
| spring-projects/spring-petclinic (Java) | 50 | 323 | 475 | 17 | 9 | 0.07 | 0.02 |
| dtolnay/anyhow (Rust) | 37 | 378 | 135 | 0 | 0 | 0.13 | 0.02 |

Import resolution (every import is one edge):

| Repository | Edges | Resolved | Ambiguous | External | Unresolved | Unresolved rate |
|---|---|---|---|---|---|---|
| flask | 629 | 256 | 77 | 291 | 5 | 0.8 % |
| express | 405 | 160 | 0 | 245 | 0 | 0 % |
| gin | 521 | 31 | 0 | 490 | 0 | 0 % |
| spring-petclinic | 475 | 24 | 0 | 451 | 0 | 0 % |
| anyhow | 148 | 71 | 0 | 76 | 1 | 0.7 % |

The other five corpus repositories (C, C++, Ruby, PHP, Swift) all parse completely and resolve with at most 0.4 %
unresolved; Swift resolves no import inside the repository (every import is a framework), and the C++ library has
21 file-level import cycles.

## Gaps this baseline shows

1. **JavaScript symbols.** Express yields 55 symbols from 142 files, far below the other languages (about 10 to 40 per
   file for the rest here, against 0.4 for Express). The likely cause is that the extractor misses assignment and
   `module.exports` patterns; this was not investigated. A JavaScript graph would be nearly empty today.
2. **Ambiguous imports in Python.** 12 % of flask's imports (77 of 629) resolve to several candidates and are not
   narrowed.
3. **Calls outside Python and TypeScript.** None exist. Go, Java and Rust repositories have symbols and imports but no
   call or reference edges.
4. **Structural profile is small.** Flask alone has 1,015 symbols, over the 1,000-symbol cap of the structural
   profile; gin has 2,019. The graph tables cannot hold a real repository today.
5. **Inheritance and symbols are facts, not graph edges.** They are not queryable as a graph.
6. **No TypeScript fixture** in the pinned corpus (Express is JavaScript).
7. **Not measured here:** the structural (code property graph) pipeline on the corpus, and peak memory. The numbers
   above are for facts and the dependency graph.

## Candidate golden fixtures (owner to confirm)

Five repositories of 30 to 300 files with permissive licences, one per language, for the accuracy fixtures:

| Language | Candidate | Already pinned and cached | Note |
|---|---|---|---|
| Python | pallets/flask | yes | licence to confirm (believed BSD-3-Clause) |
| Go | gin-gonic/gin | yes | believed MIT |
| Java | spring-projects/spring-petclinic | yes | believed Apache-2.0 |
| Rust | dtolnay/anyhow | yes | believed MIT or Apache-2.0 |
| TypeScript | not pinned | no | candidates to check for licence and size: `sindresorhus/ky`, `typicode/lowdb` |

Express (JavaScript) is also pinned and can serve as a sixth fixture. Licences and the TypeScript size are
unverified until the owner downloads and checks them; nothing was fetched from the network for this baseline.
