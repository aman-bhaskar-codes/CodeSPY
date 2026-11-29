# Ranked repository map

A short outline of the repository that fits a token budget, with the files the rest of the code leans on first, so an
agent (or a context step) can orient itself without reading files. Built from the knowledge graph
([queries](knowledge-graph-queries.md)); available as the `repo_map` graph operation and as an optional section of the
agent's `arch_overview` tool (`map_tokens`, `focus`).

## How it is ranked and shown

- **Ranking:** personalised PageRank (power iteration, `core/dsa/pagerank.py`, no new dependency) over a file graph made
  from calls, imports, inheritance and implementation between files. An ambiguous call splits its weight among its
  candidates. Dangling files and cycles are handled; the result does not depend on input order.
- **Focus:** the task's files (a path or directory), symbols (name, qualified name or id) and words add jump weight to the
  files that match, which lifts them and their neighbours. A focus that matches nothing changes nothing.
- **Rendering:** files in rank order, each as its path and the signatures of its most used declarations (callers,
  inheritors; up to eight, then fewer when space is short), until the budget (default 2,000 tokens, at most 8,000; four
  characters a token, the same estimate the agent's context uses). A file that does not fit with eight symbols is
  tried with three, one, then its path alone; when not even that fits, the map ends.
- Signatures come from the facts (`(name: type, ...) -> type`); the structural source carries none, so its map shows
  names only.

## Measured (the pinned corpus, 2,000 tokens, this machine)

| Repository | Time | Tokens | Files shown | Top files |
|---|---|---|---|---|
| flask | 1 ms | 1,968 | 26 of 83 | `src/flask/__init__.py`, `globals.py`, `typing.py` |
| express | 3 ms | 1,318 | 142 of 142 | `index.js`, `lib/express.js`, `lib/utils.js` |
| gin | 5 ms | 1,972 | 22 of 99 | `debug.go`, `context.go`, `utils.go` |
| spring-petclinic | 1 ms | 1,944 | 33 of 50 | `BaseEntity`, `NamedEntity`, `Person`, `Owner` |
| anyhow | 1 ms | 1,892 | 37 of 37 | `src/lib.rs`, `error.rs`, `ptr.rs`, `context.rs` |

The orderings look plausible (the base types of petclinic, the core files of gin and anyhow) but were not judged by
anyone against a standard; gin's `debug.go` above `gin.go` shows ranking by incoming edges alone is not the same as
importance.

## Checks

`backend/tests/knowledge_graph/test_repo_map.py`: PageRank sums to one, favours what others lean on, handles cycles and
dangling and stray edges, ignores input order, and is pulled toward a focus; the map puts the most relied-on file
first with signatures, respects the budget (also a tight one), changes ranking for a path, symbol or word focus, is
deterministic, and is empty for an empty graph. `test_kg_tools.py` covers the `arch_overview` section.

## Not done

- **C3 (context assembly)** does not exist yet, so nothing adds the map to every prompt; the agent asks for it through
  `arch_overview`. The plan's "small automatic map in every prompt" is not built.
- No evaluation that the map helps an agent (tokens or accuracy); that needs the evaluation harness extended.
- Test files are ranked like any other; there is no down-weighting. Python repositories rank on imports only (no call
  facts). The route carries the budget in its existing `limit` parameter when it is 200 or more, which is awkward.
