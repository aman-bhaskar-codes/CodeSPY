# Entrypoints and features

The knowledge graph now says where a repository is entered from outside and groups the code those entrypoints reach
into features ([queries](knowledge-graph-queries.md), [tools](agent-graph-tools.md)). Static analysis of per-file facts
only; names come from the code (route prefix, command, directory), never from a model.

## Entrypoint kinds and their signals

| Kind | Signal |
|---|---|
| `http_route` | route facts: Flask, FastAPI, Spring, Express, Go routers (gin, echo, chi, fiber, mux) |
| `cli` | Go `func main`; Rust `src/main.rs` or `src/bin/*.rs`; Java `static` `main`; a Python package's `__main__.py` |
| `worker` | decorators and annotations: Celery `task`/`shared_task`, `KafkaListener`, `RabbitListener`, `SqsListener`, `JmsListener` |
| `scheduled` | `Scheduled`, `periodic_task`, cron decorators |
| `event_handler` | `EventListener`, `Subscribe`, `receiver`; and any route whose path or handler says `webhook` |
| `ui_route` | Next.js file routes (`pages/`, `app/**/page`) |
| `library_export` | only when nothing else enters the code: a library's exports from its shallowest `lib.rs`, `index.js/ts` or `__init__.py` |

## In the graph

An entrypoint is a node (`entry:{kind}:{key}`) with an `enters` edge to its handler (the handler is found by qualified
name, then by unique name in the file; otherwise the edge goes to the module and is marked `inferred`). Entrypoints
with the same group (the first route segment that is not a prefix, version or parameter; a command's name; a class)
seed one feature (`feat:{slug}`). A feature's members are what its seeds reach by calls within six hops; each member
has a `part_of` edge (basis `derived`) to its feature. A declaration reached by more than 30 % of the features, and at
least two, is shared infrastructure and goes to a `platform` feature instead; any other declaration belongs to the
feature that reaches it in the fewest hops. Two operations answer questions about them, `feature` (the list, or one
feature's entrypoints, code by file, outside libraries and covering tests) and `entrypoints` (by kind), the overview
counts them, and the agent has `kg_feature`.

## Measured

**Labelled fixtures** (agent-authored labels; small): entrypoint recall and precision and feature agreement
(adjusted Rand index over the labelled declarations):

| Fixture | Entrypoint recall | Precision | Feature ARI |
|---|---|---|---|
| Go service (gin, a command, a webhook) | 1.00 | 1.00 | 1.00 |
| Java service (Spring, a scheduled job) | 1.00 | 1.00 | 1.00 |
| JavaScript service (Express) | 1.00 | 1.00 | 1.00 |
| Rust command | 1.00 | 1.00 | 1.00 |
| Python app (Flask, Celery, `__main__`) | 0.83 | 1.00 | none (no call facts) |

The Python miss is deliberate: `app.add_url_rule("/legacy", ...)` registers a route the rules do not know. These are
rule-behaviour checks written by the same agent as the rules, not an independent accuracy result; the plan's targets
(90 % of hand-labelled entrypoints, ARI 0.6) need the owner's labels on real repositories.

**Pinned corpus** (counts only, no labels): flask 33 routes, 3 Celery workers, 1 `python -m` command; gin 11 routes
(examples and tests); spring-petclinic 17 routes and 4 `main` methods, with `owners` the largest feature (37
declarations); express and anyhow have no entrypoint other than 1 and 13 library exports. Building the graph with
entrypoints and features takes 0.03 to 0.26 s on these repositories.

## Not done, and what the corpus shows

- Python has no call facts, so its features hold only the handlers; a Python service gets entrypoints but shallow features.
- Feature names are only as good as the route paths: gin's examples give groups such as `1get`, `test` and `root`.
- Routes registered through calls the rules do not know (`add_url_rule`, `Handle`, `Any`), React Router and Vue Router
  pages, queue consumers without an annotation, Python's `if __name__ == "__main__"` and `[project.scripts]`, and npm
  `bin` are not detected.
- Entrypoints and features are derived each time the facts graph is built; they are not stored in an analysis run, and
  the structural (code property graph) source has none.
- Hubs from the architecture analytics are not used to find shared infrastructure; only the 30 % reach rule is.
- Feature quality on real repositories is unmeasured; the golden fixtures and owner labels from the quality phase are
  the way to measure it.

## Checks

`backend/tests/ast_facts/test_entrypoints.py` (each rule, groups, determinism), `backend/tests/knowledge_graph/test_features.py`
(derivation rules including the platform threshold, nodes and edges in the graph, both operations, overview),
`backend/tests/agent/tools/test_kg_tools.py` (`kg_feature`), and the quality gate (`python scripts/kg_eval.py --check`)
with the new fixtures.
