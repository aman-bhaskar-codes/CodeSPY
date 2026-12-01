"""Knowledge graph quality: symbol recall and call precision/recall against labelled fixtures.

    python scripts/kg_eval.py                       print the metrics for evals/kg/fixtures
    python scripts/kg_eval.py --check               fail on a drop of more than two points against the baseline
    python scripts/kg_eval.py --update              rewrite evals/kg/baseline.json after a reviewed change
    python scripts/kg_eval.py --sample REPO N       write N call sites of a corpus repository for hand labelling
    python scripts/kg_eval.py --labels FILE         score a hand-labelled sample file

Fixtures are small projects under ``evals/kg/fixtures/<language>/`` whose source lines carry their own labels:
``// expect: callee=path::Owner.name; other=external`` (``#`` in Python). A target is ``path::Tail`` (the
declaration the call truly reaches) or ``external`` (library, standard library or builtin). The labels in this
repository were written by an agent, by reading the code: they are agent-authored ground truth, not independently
validated. The sampler is how the owner labels real repositories.
"""

import argparse
import json
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from hashlib import sha256

from app.analyzers.facts import extract_facts
from app.analyzers.graph.build import FileEntry, resolve_imports
from app.analyzers.graph.call_resolution import ResolvedCall, resolve_calls
from app.analyzers.registry import FACT_DIALECTS
from app.contracts.structure import AnalysisBudget, SourceUnitV1
from app.services.knowledge_graph.facts_source import build_from_facts

FIXTURES = ROOT / "evals" / "kg" / "fixtures"
BASELINE = ROOT / "evals" / "kg" / "baseline.json"
TOLERANCE = 0.02
GATED = (
    "symbol_recall",
    "call_site_recall",
    "precision_resolved",
    "recall_resolved_or_ambiguous",
    "external_agreement",
)
EXPECT = re.compile(r"(?://|#)\s*expect:\s*(.*)$")


@dataclass(frozen=True)
class Label:
    path: str
    line: int
    callee: str
    target: str  # "external" or "path::Tail"


def load_project(directory: Path) -> tuple[list[FileEntry], list[Label]]:
    entries: list[FileEntry] = []
    labels: list[Label] = []
    budget = AnalysisBudget(wall_seconds=600.0, max_syntax_nodes=10**8)
    for file in sorted(directory.rglob("*")):
        if not file.is_file() or file.name == "expected.json":
            continue
        rel = file.relative_to(directory).as_posix()
        language = FACT_DIALECTS.get(file.suffix.casefold())
        if language is None:
            continue
        data = file.read_bytes()
        unit = SourceUnitV1(
            file_id=uuid4(),
            path=rel,
            sha256=sha256(data).hexdigest(),
            data=data,
            language=language,
        )
        facts = extract_facts(unit, budget)
        entries.append(FileEntry(facts.file_id, rel, language, facts))
        for number, text in enumerate(data.decode().splitlines(), start=1):
            match = EXPECT.search(text)
            if not match or match.group(1).strip() == "none":
                continue
            for part in match.group(1).split(";"):
                callee, _, target = part.strip().partition("=")
                if callee and target:
                    labels.append(Label(rel, number, callee.strip(), target.strip()))
    return entries, labels


def tail_matches(call: ResolvedCall, wanted: str) -> bool:
    path, _, tail = wanted.partition("::")
    return any(
        t.path == path
        and (t.qualified_name == tail or t.qualified_name.endswith("." + tail))
        for t in call.targets
    )


def score(
    entries: list[FileEntry], labels: list[Label], expected_symbols: list[str]
) -> dict[str, object]:
    started = time.perf_counter()
    imports = resolve_imports(entries)
    calls = resolve_calls(entries, imports)
    elapsed = time.perf_counter() - started
    by_key: dict[tuple[str, int, str], ResolvedCall] = {}
    for call in calls:
        by_key.setdefault((call.path, call.range.start_line, call.callee), call)
    labelled = {(l.path, l.line, l.callee) for l in labels}
    unlabelled = sorted(k for k in by_key if k not in labelled)
    found = [l for l in labels if (l.path, l.line, l.callee) in by_key]
    internal = [l for l in found if l.target != "external"]
    external = [l for l in found if l.target == "external"]
    resolved_labelled = [
        (l, by_key[(l.path, l.line, l.callee)])
        for l in found
        if by_key[(l.path, l.line, l.callee)].resolution == "resolved"
    ]
    correct = sum(
        1
        for l, c in resolved_labelled
        if l.target != "external" and tail_matches(c, l.target)
    )
    recalled = sum(
        1
        for l in internal
        if (c := by_key[(l.path, l.line, l.callee)]).resolution
        in {"resolved", "ambiguous"}
        and tail_matches(c, l.target)
    )
    not_internal = sum(
        1
        for l in internal
        if by_key[(l.path, l.line, l.callee)].resolution in {"unresolved", "external"}
    )
    ext_ok = sum(
        1
        for l in external
        if by_key[(l.path, l.line, l.callee)].resolution in {"external", "unresolved"}
    )
    issues: list[str] = []
    for l in labels:
        c = by_key.get((l.path, l.line, l.callee))
        if c is None:
            issues.append(f"not extracted: {l.path}:{l.line} {l.callee}")
        elif l.target == "external" and c.resolution in {"resolved", "ambiguous"}:
            issues.append(
                f"external called internal: {l.path}:{l.line} {l.callee} -> {[t.qualified_name for t in c.targets]}"
            )
        elif (
            l.target != "external"
            and c.resolution == "resolved"
            and not tail_matches(c, l.target)
        ):
            issues.append(
                f"wrong target: {l.path}:{l.line} {l.callee} -> {[(t.path, t.qualified_name) for t in c.targets]} want {l.target}"
            )
        elif l.target != "external" and c.resolution in {"unresolved", "external"}:
            issues.append(
                f"missed: {l.path}:{l.line} {l.callee} ({c.resolution}, {c.reason or c.external})"
            )
    symbols_found = 0
    missing: list[str] = []
    for item in expected_symbols:
        location, _, kind = item.rpartition(":")
        path, _, tail = location.partition("::")
        entry = next((e for e in entries if e.path == path), None)
        ok = entry is not None and any(
            s.kind == kind
            and (s.qualified_name == tail or s.qualified_name.endswith("." + tail))
            for s in entry.facts.symbols
        )
        symbols_found += ok
        if not ok:
            missing.append(item)

    def ratio(n: int, d: int) -> float | None:
        return round(n / d, 4) if d else None

    return {
        "files": len(entries),
        "labels": len(labels),
        "labelled_internal": len(internal),
        "labelled_external": len(external),
        "unlabelled_calls": len(unlabelled),
        "symbol_recall": ratio(symbols_found, len(expected_symbols)),
        "call_site_recall": ratio(len(found), len(labels)),
        "precision_resolved": ratio(correct, len(resolved_labelled)),
        "recall_resolved_or_ambiguous": ratio(recalled, len(internal)),
        "unresolved_rate": ratio(not_internal, len(internal)),
        "external_agreement": ratio(ext_ok, len(external)),
        "ambiguous_share": ratio(
            sum(
                1
                for l in internal
                if by_key[(l.path, l.line, l.callee)].resolution == "ambiguous"
            ),
            len(internal),
        ),
        "seconds_per_1000_files": round(elapsed / len(entries) * 1000, 3)
        if entries
        else None,
        "_missing_symbols": missing,
        "_issues": issues,
        "_unlabelled": [f"{p}:{n} {c}" for p, n, c in unlabelled],
    }


def adjusted_rand(truth: list[str], predicted: list[str]) -> float | None:
    """The adjusted Rand index of two labelings of the same items (1 = identical groupings, 0 = chance)."""
    from math import comb

    n = len(truth)
    if n < 2:
        return None
    table: dict[tuple[str, str], int] = {}
    for a, b in zip(truth, predicted, strict=True):
        table[(a, b)] = table.get((a, b), 0) + 1
    rows: dict[str, int] = {}
    cols: dict[str, int] = {}
    for (a, b), c in table.items():
        rows[a] = rows.get(a, 0) + c
        cols[b] = cols.get(b, 0) + c
    index = sum(comb(c, 2) for c in table.values())
    expected = (
        sum(comb(c, 2) for c in rows.values())
        * sum(comb(c, 2) for c in cols.values())
        / comb(n, 2)
    )
    maximum = (
        sum(comb(c, 2) for c in rows.values()) + sum(comb(c, 2) for c in cols.values())
    ) / 2
    if maximum == expected:
        return 1.0
    return round((index - expected) / (maximum - expected), 4)


def entry_feature_metrics(
    entries: list[FileEntry], inventory: list[str], expected: dict
) -> dict[str, object]:  # type: ignore[type-arg]
    graph = build_from_facts(uuid4(), entries, inventory)
    system = {
        f"{n.properties.get('entry_kind')}|{n.name}"
        for n in graph.nodes.values()
        if n.kind == "entrypoint"
    }
    wanted = set(expected.get("entrypoints", []))
    hits = system & wanted
    out: dict[str, object] = {
        "entrypoint_recall": round(len(hits) / len(wanted), 4) if wanted else None,
        "entrypoint_precision": round(len(hits) / len(system), 4)
        if wanted and system
        else (0.0 if wanted else None),
        "_entrypoints_missed": sorted(wanted - system),
        "_entrypoints_extra": sorted(system - wanted),
        "feature_ari": None,
        "_features": {},
    }
    labelled = expected.get("features")
    if labelled:
        node_feature: dict[str, str] = {}
        for edge in graph.edges:
            if (
                edge.kind == "part_of"
                and graph.nodes[edge.target].kind == "feature"
                and graph.nodes[edge.source].kind != "entrypoint"
            ):
                node_feature.setdefault(edge.source, graph.nodes[edge.target].name)
        truth: list[str] = []
        predicted: list[str] = []
        observed: dict[str, str] = {}
        for feature, symbols in labelled.items():
            for item in symbols:
                path, _, tail = item.partition("::")
                match = next(
                    (
                        i
                        for i, n in graph.nodes.items()
                        if n.file_path == path
                        and (
                            n.qualified_name == tail
                            or n.qualified_name.endswith("." + tail)
                        )
                        and n.kind != "module"
                    ),
                    None,
                )
                got = (
                    node_feature.get(match, f"none:{item}") if match else f"none:{item}"
                )
                truth.append(feature)
                predicted.append(got)
                observed[item] = got
        out["feature_ari"] = adjusted_rand(truth, predicted)
        out["_features"] = {
            k: v
            for k, v in observed.items()
            if labelled
            and any(k in s for s in labelled.values())
            and v != next(f for f, s in labelled.items() if k in s)
        }
    return out


def run_fixtures() -> dict[str, dict[str, object]]:
    out: dict[str, dict[str, object]] = {}
    for directory in sorted(p for p in FIXTURES.iterdir() if p.is_dir()):
        expected = json.loads((directory / "expected.json").read_text())
        entries, labels = load_project(directory)
        metrics = score(entries, labels, expected["symbols"])
        if not expected.get("labelled_calls", True):
            for key in (
                "call_site_recall",
                "precision_resolved",
                "recall_resolved_or_ambiguous",
                "unresolved_rate",
                "external_agreement",
                "ambiguous_share",
                "symbol_recall",
            ):
                metrics[key] = None
            metrics["unlabelled_calls"], metrics["_unlabelled"], metrics["_issues"] = (
                0,
                [],
                [],
            )
        metrics.update(
            entry_feature_metrics(entries, [e.path for e in entries], expected)
        )
        out[directory.name] = metrics
    return out


def public(metrics: dict[str, dict[str, object]]) -> dict[str, dict[str, object]]:
    return {
        lang: {k: v for k, v in m.items() if not k.startswith("_")}
        for lang, m in metrics.items()
    }


def check(metrics: dict[str, dict[str, object]]) -> list[str]:
    problems: list[str] = []
    baseline = json.loads(BASELINE.read_text()) if BASELINE.exists() else {}
    for lang, m in metrics.items():
        if m["unlabelled_calls"]:
            problems.append(
                f"{lang}: {m['unlabelled_calls']} extracted calls carry no label: {m['_unlabelled']}"
            )
        for name in GATED:
            now, before = m.get(name), baseline.get(lang, {}).get(name)
            if before is not None and (now is None or now < before - TOLERANCE):
                problems.append(f"{lang}: {name} fell from {before} to {now}")
    for lang in baseline:
        if lang not in metrics:
            problems.append(f"{lang}: fixture missing")
    if not baseline:
        problems.append("no baseline: run with --update after a review")
    return problems


def sample(repo: str, count: int) -> None:
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "report_eval", ROOT / "evals/ast/report_eval.py"
    )
    assert spec and spec.loader
    report_eval = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(report_eval)
    corpus = json.loads((ROOT / "evals/ast/corpus.json").read_text())["repos"]
    item = next(r for r in corpus if r["name"] == repo)
    archive = (
        ROOT
        / ".local"
        / "ast-corpus"
        / f"{repo.replace('/', '__')}-{item['commit']}.zip"
    )
    entries, inventory, _ = report_eval.load_entries(archive)
    files = [e for e in entries if e.language != "manifest"]
    resolved = resolve_calls(
        files,
        resolve_imports(
            files, inventory, [e for e in entries if e.language == "manifest"]
        ),
    )
    resolved = [c for c in resolved if c.resolution != "external"]
    step = max(1, len(resolved) // count)
    rows = [
        {
            "file": c.path, "line": c.range.start_line, "caller": c.caller, "callee": c.callee, "receiver": c.receiver,
            "system": {"resolution": c.resolution, "basis": c.basis, "targets": [f"{t.path}::{t.qualified_name}" for t in c.targets]},
            "label": None,
        }
        for c in sorted(resolved, key=lambda c: (c.path, c.range.start_line))[::step][:count]
    ]  # fmt: skip
    target = ROOT / "work" / "kg-label-samples" / f"{repo.replace('/', '__')}.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(
            {
                "repo": repo,
                "commit": item["commit"],
                "instructions": "set label to 'external' or 'path::Owner.name' (the declaration the call truly reaches)",
                "calls": rows,
            },
            indent=1,
        )
    )
    print(f"wrote {target.relative_to(ROOT)} ({len(rows)} calls)")


def score_labels(path: Path) -> None:
    doc = json.loads(path.read_text())
    rows = [r for r in doc["calls"] if r.get("label")]
    right = sum(
        1
        for r in rows
        if r["system"]["resolution"] == "resolved"
        and r["label"] != "external"
        and any(
            t.startswith(r["label"].split("::")[0] + "::")
            and t.endswith(r["label"].split("::", 1)[1])
            for t in r["system"]["targets"]
        )
    )
    resolved = sum(1 for r in rows if r["system"]["resolution"] == "resolved")
    print(
        json.dumps(
            {
                "labelled": len(rows),
                "resolved_by_system": resolved,
                "precision_resolved": round(right / resolved, 4) if resolved else None,
            },
            indent=1,
        )
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--update", action="store_true")
    parser.add_argument("--sample", nargs=2, metavar=("REPO", "N"))
    parser.add_argument("--labels", type=Path)
    args = parser.parse_args()
    if args.sample:
        sample(args.sample[0], int(args.sample[1]))
        return 0
    if args.labels:
        score_labels(args.labels)
        return 0
    metrics = run_fixtures()
    if args.update:
        BASELINE.write_text(
            json.dumps(public(metrics), indent=1, sort_keys=True) + "\n"
        )
        print(f"wrote {BASELINE.relative_to(ROOT)}")
        return 0
    if args.check:
        problems = check(metrics)
        for p in problems:
            print("KG QUALITY:", p, file=sys.stderr)
        print(
            "knowledge graph quality matches the baseline"
            if not problems
            else "knowledge graph quality check failed"
        )
        return 1 if problems else 0
    print(json.dumps(public(metrics), indent=1, sort_keys=True))
    for lang, m in metrics.items():
        if (
            m["_missing_symbols"]
            or m["_unlabelled"]
            or m["_issues"]
            or m.get("_entrypoints_missed")
            or m.get("_entrypoints_extra")
            or m.get("_features")
        ):
            print(
                lang,
                "missing symbols:",
                m["_missing_symbols"],
                "unlabelled calls:",
                m["_unlabelled"],
            )
            for issue in m["_issues"]:
                print("   ", issue)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
