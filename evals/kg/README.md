# Knowledge graph quality fixtures

Small projects under `fixtures/<language>/` with their labels written on the source lines:

```
s.Put("a", "1") // expect: Put=internal/store/store.go::Store.Put
fmt.Println(x) // expect: Println=external
```

A label is `callee=target` (several separated by `;`). A target is `path::Owner.name`, the declaration the call truly
reaches, or `external` for a library, the standard library or a builtin. `expected.json` lists the symbols each fixture
must produce (`path::Owner.name:kind`). The fixtures are original code written for this repository. **The labels were
written by an agent by reading the code; they are not independently validated**, and the samples are small (6 to 11
internal calls per language), so a perfect score here is a regression check, not a claim of accuracy.

Run `python scripts/kg_eval.py` for the metrics, `--check` for the gate (a drop of more than two points in symbol
recall, call-site recall, resolved precision, resolved-or-ambiguous recall or external agreement against
`baseline.json` fails, and every extracted call must be labelled), `--update` after a reviewed change.

## Labelling a real repository (owner)

`python scripts/kg_eval.py --sample gin-gonic/gin 200` writes 200 calls of a pinned corpus repository (from the local
cache, no network) to `work/kg-label-samples/`, each with what the system answered. Set each `label` to `external` or
`path::Owner.name`, save the file under `evals/kg/labels/<repo>.json` and score it with
`python scripts/kg_eval.py --labels evals/kg/labels/<repo>.json`. Those labels are what the accuracy targets should
be judged on.

## scip-typescript fixture
`scip/scip-typescript/` (outside `fixtures/`, which the quality gate reads) holds a tiny TypeScript project (`src/`) and `index.scip`, produced once with `@sourcegraph/scip-typescript` 0.6.2
(Apache-2.0, installed with `npm install --ignore-scripts` in a throwaway folder; it type-checks sources and runs none of them):
`scip-typescript index --output index.scip` from `src/`. The index is data only; regenerate it the same way if the sources change. It embeds the
absolute path of the folder it was generated in (project root metadata); that value is not used.
