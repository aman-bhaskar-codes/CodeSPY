"""Measure the knowledge graph on a synthetic repository of N files.

    PYTHONPATH=backend python scripts/kg_scale.py [FILES] [--queries N]

Generates the repository in memory (``gen_large_repo``), extracts facts for every file in this process, builds the graph
from them and times each operation. Reports wall time per stage, peak memory, and the p50 and p95 of each query over N
random starting points. Local use only.
"""

import argparse
import importlib.util
import json
import random
import resource
import sys
import time
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.analyzers.facts import extract_facts
from app.analyzers.graph.build import FileEntry
from app.contracts.knowledge_graph import KgBudgetV1
from app.contracts.structure import AnalysisBudget, SourceUnitV1
from app.services.knowledge_graph import queries
from app.services.knowledge_graph.facts_source import build_from_facts
from app.services.knowledge_graph.repo_map import build_repo_map

spec = importlib.util.spec_from_file_location(
    "gen_large_repo", ROOT / "scripts" / "gen_large_repo.py"
)
assert spec and spec.loader
gen = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gen)

TARGETS_MS = {"search": 150, "neighbors": 300, "impact": 1000, "repo_map": 2000}


def rss_mb() -> float:
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return round(peak / (1024 * 1024 if sys.platform == "darwin" else 1024), 1)


def timed(fn):
    start = time.perf_counter()
    result = fn()
    return result, (time.perf_counter() - start) * 1000


def percentile(values: list[float], p: float) -> float:
    ordered = sorted(values)
    return round(ordered[min(len(ordered) - 1, int(len(ordered) * p))], 2)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("files", nargs="?", type=int, default=10000)
    parser.add_argument("--queries", type=int, default=100)
    args = parser.parse_args()
    budget = AnalysisBudget(wall_seconds=36000.0, max_syntax_nodes=10**10)
    started = time.perf_counter()
    entries: list[FileEntry] = []
    for rel, source in gen.generate(args.files):
        data = source.encode()
        unit = SourceUnitV1(
            file_id=uuid4(),
            path=rel,
            sha256=sha256(data).hexdigest(),
            data=data,
            language="javascript",
        )
        facts = extract_facts(unit, budget)
        entries.append(FileEntry(facts.file_id, rel, "javascript", facts))
    extract_s = time.perf_counter() - started
    graph, build_ms = timed(
        lambda: build_from_facts(uuid4(), entries, [e.path for e in entries])
    )
    report: dict[str, object] = {
        "files": args.files,
        "extract_seconds": round(extract_s, 1),
        "extract_ms_per_file": round(extract_s * 1000 / args.files, 2),
        "build_seconds": round(build_ms / 1000, 1),
        "nodes": len(graph.nodes),
        "edges": len(graph.edges),
        "entrypoints": graph.entrypoints,
        "features": graph.features,
        "peak_rss_mb": rss_mb(),
    }
    rng = random.Random(1)
    functions = [i for i, n in graph.nodes.items() if n.kind == "function"]
    seeds = [rng.choice(functions) for _ in range(args.queries)]
    b = KgBudgetV1()
    ops = {
        "search": lambda s: queries.search(graph, graph.nodes[s].name, [], 20, b),
        "symbol": lambda s: queries.symbol(graph, s, b),
        "neighbors": lambda s: queries.neighbors(graph, s, ["calls"], "out", 2, b),
        "impact": lambda s: queries.impact(graph, s, b),
        "outline": lambda s: queries.file_outline(
            graph, graph.nodes[s].file_path or "", b
        ),
    }
    for name, op in ops.items():
        times = [timed(lambda seed=seed, op=op: op(seed))[1] for seed in seeds]
        report[name] = {
            "p50_ms": percentile(times, 0.5),
            "p95_ms": percentile(times, 0.95),
        }
    repo_times = [
        timed(lambda: build_repo_map(graph, budget_tokens=2000))[1] for _ in range(3)
    ]
    report["repo_map"] = {
        "p50_ms": percentile(repo_times, 0.5),
        "p95_ms": percentile(repo_times, 0.95),
    }
    report["overview_ms"] = round(timed(lambda: queries.overview(graph, b))[1], 1)
    report["feature_list_ms"] = round(
        timed(lambda: queries.feature(graph, None, b))[1], 1
    )
    report["peak_rss_mb"] = rss_mb()
    report["targets_ms_p95"] = TARGETS_MS
    report["within_targets"] = {
        k: report[k]["p95_ms"] <= v for k, v in TARGETS_MS.items()
    }  # type: ignore[index]
    print(json.dumps(report, indent=1))


if __name__ == "__main__":
    main()
