# Graph quality fixtures and gate

A labelled measurement of the knowledge graph's symbols and calls, and a gate that stops it getting worse. Fixtures,
labelling workflow and scoring are in `evals/kg/` and `scripts/kg_eval.py`; the gate runs in
`backend/tests/knowledge_graph/test_quality_gate.py`.

## What is measured, per language

Symbol recall (expected declarations found), call-site recall (labelled calls extracted), call precision (a call the
system calls `resolved` reaches the labelled declaration), call recall (a labelled internal call is `resolved` or
`ambiguous` with the true declaration among the candidates), unresolved rate, external agreement (a labelled library
call is not attributed to the repository), ambiguous share, and resolution time per 1,000 files.

## Baseline (labelled fixtures: 3 to 5 files and 10 to 17 labelled calls per language)

| Language | Symbol recall | Call-site recall | Precision (resolved) | Recall (resolved or ambiguous) | External agreement | Ambiguous share |
|---|---|---|---|---|---|---|
| Go | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 0.18 |
| Java | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 0.11 |
| Rust | 1.00 | 0.92 | 1.00 | 1.00 | 1.00 | 0.00 |
| JavaScript | 1.00 | 1.00 | 0.89 | 1.00 | 0.89 | 0.00 |
| TypeScript | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 0.33 |
| Python | 1.00 | none | none | none | none | none |

**Read these with care.** The fixtures are small and were written, and their labels written, by the same agent: the
labels are agent-authored ground truth, not independently validated, and a handful of calls per language cannot show
that the planned beta targets (call precision 0.88 to 0.92, recall 0.65 to 0.80) are met. This baseline is a
regression gate. The accuracy judgement needs the owner's hand-labelled samples of real repositories (below).

## Two real misses the fixtures already show

1. **JavaScript:** `this.store.get(key)` inside a class that has its own `get` method is attributed to that method.
   The call is on a library object; with no receiver types the method name alone decides. (Precision 0.89.)
2. **Rust:** a call inside a macro argument (`println!("{}", cfg.describe())`) is not extracted, because the syntax
   tree holds macro arguments as unparsed tokens. (Call-site recall 0.92.)

Fixing either raises the baseline; neither is fixed here. Python has no call facts yet, so its call metrics are empty.

## The gate

`python scripts/kg_eval.py --check` fails when symbol recall, call-site recall, resolved precision,
resolved-or-ambiguous recall or external agreement drops by more than two points against `evals/kg/baseline.json`, or
when an extracted call in a fixture has no label (so a new extraction cannot go unmeasured). `--update` rewrites the
baseline after a reviewed change.

## Labelling real repositories (owner step)

`python scripts/kg_eval.py --sample <repo> 200` writes 200 calls of a pinned corpus repository, with the system's
answer beside each, to `work/kg-label-samples/` (generated for gin, spring-petclinic, anyhow and express; the sampler
leaves out calls it already calls external). The owner sets each `label` and saves the file under
`evals/kg/labels/`; `--labels FILE` scores it. A TypeScript repository still has to be chosen and licence-checked.

## Not done

- Entrypoint recall and feature agreement (later phases) have no fixtures.
- No CI wiring beyond the test; there is no `make` target in this repository.
- Resolution time is measured on tiny projects; the per-1,000-file figure is an extrapolation, not a benchmark.
