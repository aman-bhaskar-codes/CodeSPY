# ruff: noqa: E501
"""A ranked outline of the repository that fits a token budget (ADR 0013).

Files are ranked by personalised PageRank over the graph's calls, imports and inheritance between files, so the files
the rest of the code leans on come first. When the task names files, symbols or words, the walk keeps jumping back to
them, which pulls their neighbours up. Each file is shown with the signatures of its most used declarations until the
budget is spent. Deterministic: the same graph and the same focus give the same map.
"""

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass

from app.contracts.knowledge_graph import DECLARATION_KINDS, KgNodeV1
from app.core.dsa.pagerank import pagerank
from app.services.knowledge_graph.projection import KgGraph

CHARS_PER_TOKEN = 4  # the agent context estimate (services/agent/context.py)
WEIGHTS = {"calls": 1.0, "imports": 1.0, "inherits": 1.0, "implements": 1.0, "references": 1.0}
SYMBOLS_PER_FILE = 8
SHOWN_KINDS = {"class", "interface", "struct", "enum", "trait", "function", "method"}


@dataclass(frozen=True)
class RankedFile:
    path: str
    rank: float
    shown: int


@dataclass(frozen=True)
class RepoMap:
    text: str
    files: tuple[RankedFile, ...]
    tokens: int
    total_files: int
    personalised: bool

    @property
    def truncated(self) -> bool:
        return len(self.files) < self.total_files


def tokens(text: str) -> int:
    return -(-len(text) // CHARS_PER_TOKEN)


def _files(graph: KgGraph) -> dict[str, list[KgNodeV1]]:
    by_file: dict[str, list[KgNodeV1]] = defaultdict(list)
    for node in graph.nodes.values():
        if node.file_path and node.kind in DECLARATION_KINDS:
            by_file[node.file_path].append(node)
    return by_file


def _edges(graph: KgGraph) -> dict[tuple[str, str], float]:
    if graph._file_edges is not None:
        return graph._file_edges
    weights: dict[tuple[str, str], float] = defaultdict(float)
    for edge in graph.edges:
        base = WEIGHTS.get(edge.kind)
        if base is None:
            continue
        a, b = graph.nodes.get(edge.source), graph.nodes.get(edge.target)
        if (
            a is None
            or b is None
            or not a.file_path
            or not b.file_path
            or a.file_path == b.file_path
        ):
            continue
        candidates = edge.properties.get("candidates")
        share = 1.0 / candidates if isinstance(candidates, int) and candidates > 1 else 1.0
        weights[(a.file_path, b.file_path)] += base * share  # an ambiguous call splits its weight
    graph._file_edges = dict(weights)  # the graph is not edited after it is built
    return graph._file_edges


def _focus(
    graph: KgGraph,
    by_file: dict[str, list[KgNodeV1]],
    paths: Sequence[str],
    symbols: Sequence[str],
    text: str | None,
) -> dict[str, float]:
    jump: dict[str, float] = defaultdict(float)
    for path in paths:
        hits = [f for f in by_file if f == path or f.startswith(path.rstrip("/") + "/")]
        for f in hits:
            jump[f] += 1.0 / len(hits)
    wanted = {s.lower() for s in symbols}
    if wanted:
        for node in graph.nodes.values():
            if node.file_path in by_file and (
                node.id in symbols
                or node.name.lower() in wanted
                or node.qualified_name.lower() in wanted
            ):
                jump[node.file_path or ""] += 1.0
    for word in {w.lower().strip(".,:;()") for w in (text or "").split() if len(w) >= 3}:
        for node in graph.nodes.values():
            if (
                node.file_path in by_file
                and node.kind in SHOWN_KINDS
                and word in (node.name.lower(), node.qualified_name.lower().rsplit(".", 1)[-1])
            ):
                jump[node.file_path or ""] += 0.5
    jump.pop("", None)
    return dict(jump)


def _use(graph: KgGraph, node: KgNodeV1) -> int:
    return sum(
        1 for e in graph.inc.get(node.id, []) if e.kind in {"calls", "inherits", "implements"}
    )


def _block(
    graph: KgGraph, path: str, rank: float, members: list[KgNodeV1], limit: int
) -> tuple[str, int]:
    shown = [n for n in members if n.kind in SHOWN_KINDS]
    shown.sort(key=lambda n: (-_use(graph, n), n.range.start_byte if n.range else 0, n.id))
    chosen = sorted(shown[:limit], key=lambda n: (n.range.start_byte if n.range else 0, n.id))
    lines = [f"{path}"]
    for n in chosen:
        indent = "    " if n.kind == "method" else "  "
        signature = n.properties.get("signature")
        lines.append(f"{indent}{n.kind} {n.name}{signature if isinstance(signature, str) else ''}")
    return "\n".join(lines), len(chosen)


def build_repo_map(
    graph: KgGraph,
    *,
    budget_tokens: int = 2000,
    focus_paths: Sequence[str] = (),
    focus_symbols: Sequence[str] = (),
    focus_text: str | None = None,
) -> RepoMap:
    by_file = _files(graph)
    jump = _focus(graph, by_file, focus_paths, focus_symbols, focus_text)
    rank = pagerank(list(by_file), _edges(graph), jump or None, tolerance=1e-7)
    order = sorted(by_file, key=lambda f: (-rank[f], f))
    out: list[str] = []
    ranked: list[RankedFile] = []
    used = 0
    for path in order:
        for limit in (SYMBOLS_PER_FILE, 3, 1, 0):
            block, count = _block(graph, path, rank[path], by_file[path], limit)
            cost = tokens(block) + 1
            if used + cost <= budget_tokens:
                out.append(block)
                ranked.append(RankedFile(path, round(rank[path], 6), count))
                used += cost
                break
        else:
            break  # not even the path fits: the map is full
    text = "\n".join(out)
    return RepoMap(text, tuple(ranked), tokens(text), len(by_file), bool(jump))
