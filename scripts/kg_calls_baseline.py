"""Measure call extraction and resolution over the pinned corpus (local zips; no network).

Usage: PYTHONPATH=backend python scripts/kg_calls_baseline.py [repo-name ...]
"""

import importlib.util
import json
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("report_eval", ROOT / "evals/ast/report_eval.py")
assert spec and spec.loader
report_eval = importlib.util.module_from_spec(spec)
spec.loader.exec_module(report_eval)

from app.analyzers.graph.build import resolve_imports  # noqa: E402
from app.analyzers.graph.call_resolution import resolve_calls  # noqa: E402

CACHE = ROOT / ".local" / "ast-corpus"
MANIFEST = json.loads((ROOT / "evals/ast/corpus.json").read_text())


def measure(name: str, commit: str, archive: Path) -> dict[str, object]:
    entries, inventory, _ = report_eval.load_entries(archive)
    files = [e for e in entries if e.language != "manifest"]
    manifests = [e for e in entries if e.language == "manifest"]
    started = time.perf_counter()
    imports = resolve_imports(files, inventory, manifests)
    calls = resolve_calls(files, imports)
    seconds = time.perf_counter() - started
    by = Counter(c.resolution for c in calls)
    inferred = sum(1 for c in calls if c.resolution == "resolved" and c.basis == "inferred")
    sites = sum(len(e.facts.calls) for e in files)
    reasons = Counter(c.reason for c in calls if c.resolution == "unresolved")
    return {
        "name": name,
        "files": len(files),
        "call_sites": sites,
        "resolved": by["resolved"],
        "resolved_inferred": inferred,
        "ambiguous": by["ambiguous"],
        "external": by["external"],
        "unresolved": by["unresolved"],
        "unresolved_reasons": dict(reasons),
        "resolve_seconds": round(seconds, 3),
    }


def main() -> None:
    wanted = set(sys.argv[1:])
    out = []
    for repo in MANIFEST["repos"]:
        if wanted and repo["name"] not in wanted:
            continue
        archive = CACHE / f"{repo['name'].replace('/', '__')}-{repo['commit']}.zip"
        if archive.exists():
            out.append(measure(repo["name"], repo["commit"], archive))
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
