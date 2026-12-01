# ruff: noqa: E501
"""The graph operations over an in-memory read model. Each one stops at its budget and says why."""

import time
from bisect import bisect_left
from collections import defaultdict, deque
from collections.abc import Callable
from typing import Literal

from app.contracts.knowledge_graph import (
    KgBudgetUsedV1,
    KgBudgetV1,
    KgEdgeKind,
    KgEdgeV1,
    KgGroupV1,
    KgNodeV1,
    KgResultV1,
)
from app.services.knowledge_graph.projection import KgGraph

Reason = Literal["nodes", "edges", "depth", "visited", "time", "limit"]
IMPACT_KINDS = frozenset({"calls", "references", "imports", "tests"})
IMPACT_DEPTH, IMPACT_NODES = 4, 500
PATH_DEPTH, PATH_VISITED, PATH_COUNT = 8, 2000, 3
SYMBOL_EDGES_EACH_WAY = 20
OUTLINE_LIMIT = 300
HUBS = 10


class UnknownNodeError(LookupError):
    pass


class _Meter:
    def __init__(self, budget: KgBudgetV1, clock: Callable[[], float]) -> None:
        self.budget, self.clock, self.start = budget, clock, clock()
        self.visited = 0
        self.reason: Reason | None = None

    def stop(self, reason: Reason) -> None:
        self.reason = self.reason or reason

    def out_of_time(self) -> bool:
        if (self.clock() - self.start) * 1000 > self.budget.wall_ms:
            self.stop("time")
            return True
        return False

    def used(self, nodes: int, edges: int) -> KgBudgetUsedV1:
        return KgBudgetUsedV1(
            nodes=nodes,
            edges=edges,
            visited=self.visited,
            elapsed_ms=int((self.clock() - self.start) * 1000),
        )


def _node(graph: KgGraph, ident: str) -> KgNodeV1:
    node = graph.nodes.get(ident)
    if node is None:
        raise UnknownNodeError(ident)
    return node


def _result(
    graph: KgGraph,
    op: str,
    meter: _Meter,
    nodes: list[KgNodeV1],
    edges: list[KgEdgeV1],
    **extra: object,
) -> KgResultV1:
    return KgResultV1(
        operation=op,
        run_id=graph.run_id,
        nodes=nodes,
        edges=edges,
        truncated=meter.reason is not None,
        truncation_reason=meter.reason,
        budget_used=meter.used(len(nodes), len(edges)),
        **extra,  # type: ignore[arg-type]
    )


def _adjacent(
    graph: KgGraph, ident: str, direction: str, kinds: frozenset[str]
) -> list[tuple[KgEdgeV1, str]]:
    found: list[tuple[KgEdgeV1, str]] = []
    if direction in ("out", "both"):
        found += [(e, e.target) for e in graph.out.get(ident, []) if not kinds or e.kind in kinds]
    if direction in ("in", "both"):
        found += [(e, e.source) for e in graph.inc.get(ident, []) if not kinds or e.kind in kinds]
    return sorted(found, key=lambda pair: (pair[1], pair[0].kind))


def symbol(
    graph: KgGraph, ident: str, budget: KgBudgetV1, clock: Callable[[], float] = time.monotonic
) -> KgResultV1:
    meter = _Meter(budget, clock)
    node = _node(graph, ident)
    outgoing = graph.out.get(ident, [])
    incoming = graph.inc.get(ident, [])
    edges = [*outgoing[:SYMBOL_EDGES_EACH_WAY], *incoming[:SYMBOL_EDGES_EACH_WAY]]
    if len(outgoing) > SYMBOL_EDGES_EACH_WAY or len(incoming) > SYMBOL_EDGES_EACH_WAY:
        meter.stop("limit")
    others = {e.source for e in edges} | {e.target for e in edges}
    nodes = [node, *[graph.nodes[i] for i in sorted(others - {ident}) if i in graph.nodes]]
    return _result(graph, "symbol", meter, nodes, edges)


def neighbors(
    graph: KgGraph,
    ident: str,
    kinds: list[KgEdgeKind],
    direction: str,
    depth: int,
    budget: KgBudgetV1,
    clock: Callable[[], float] = time.monotonic,
) -> KgResultV1:
    meter = _Meter(budget, clock)
    seed = _node(graph, ident)
    wanted = frozenset(kinds)
    seen: dict[str, int] = {ident: 0}
    order = [ident]
    edges: dict[tuple[str, str, str], KgEdgeV1] = {}
    queue: deque[str] = deque([ident])
    limit_depth = min(depth, budget.max_depth)
    while queue and meter.reason is None:
        current = queue.popleft()
        level = seen[current]
        if level >= limit_depth:
            if depth > budget.max_depth and _adjacent(graph, current, direction, wanted):
                meter.stop("depth")
            continue
        for edge, other in _adjacent(graph, current, direction, wanted):
            if meter.out_of_time():
                break
            meter.visited += 1
            if meter.visited > budget.max_visited:
                meter.stop("visited")
                break
            if other not in graph.nodes:
                continue
            key = (edge.source, edge.target, edge.kind)
            if key not in edges:
                if len(edges) >= budget.max_edges:
                    meter.stop("edges")
                    break
                edges[key] = edge
            if other not in seen:
                if len(seen) >= budget.max_nodes:
                    meter.stop("nodes")
                    break
                seen[other] = level + 1
                order.append(other)
                queue.append(other)
    nodes = [seed, *[graph.nodes[i] for i in order[1:]]]
    return _result(graph, "neighbors", meter, nodes, list(edges.values()))


def path(
    graph: KgGraph,
    source: str,
    target: str,
    kinds: list[KgEdgeKind],
    budget: KgBudgetV1,
    clock: Callable[[], float] = time.monotonic,
) -> KgResultV1:
    """Up to three shortest directed paths from source to target."""
    meter = _Meter(budget, clock)
    _node(graph, source)
    _node(graph, target)
    wanted = frozenset(kinds)
    depth_of: dict[str, int] = {source: 0}
    preds: dict[str, list[KgEdgeV1]] = defaultdict(list)
    queue: deque[str] = deque([source])
    found_at: int | None = None
    while queue and meter.reason is None:
        current = queue.popleft()
        level = depth_of[current]
        if found_at is not None and level >= found_at:
            break
        if level >= min(PATH_DEPTH, budget.max_depth * 3):
            meter.stop("depth")
            break
        for edge, other in _adjacent(graph, current, "out", wanted):
            if meter.out_of_time():
                break
            meter.visited += 1
            if meter.visited > min(PATH_VISITED, budget.max_visited):
                meter.stop("visited")
                break
            if other not in graph.nodes:
                continue
            if other not in depth_of:
                depth_of[other] = level + 1
                queue.append(other)
            if depth_of[other] == level + 1:
                preds[other].append(edge)
                if other == target:
                    found_at = level + 1
    paths: list[list[KgEdgeV1]] = []

    def walk(at: str, tail: list[KgEdgeV1]) -> None:
        if len(paths) >= PATH_COUNT:
            return
        if at == source:
            paths.append(list(reversed(tail)))
            return
        for edge in preds.get(at, []):
            walk(edge.source, [*tail, edge])

    if target in preds or source == target:
        walk(target, [])
    ids = {source}
    edges: list[KgEdgeV1] = []
    for p in paths:
        for e in p:
            ids.update((e.source, e.target))
            if e not in edges:
                edges.append(e)
    nodes = [graph.nodes[i] for i in sorted(ids)]
    return _result(
        graph,
        "path",
        meter,
        nodes,
        edges,
        summary={"paths": len(paths), "length": len(paths[0]) if paths else 0},
    )


def impact(
    graph: KgGraph, ident: str, budget: KgBudgetV1, clock: Callable[[], float] = time.monotonic
) -> KgResultV1:
    """Everything that depends on a node: the reverse closure of calls, references, imports and tests."""
    meter = _Meter(budget, clock)
    seed = _node(graph, ident)
    seen: dict[str, int] = {ident: 0}
    edges: list[KgEdgeV1] = []
    queue: deque[str] = deque([ident])
    max_nodes = min(IMPACT_NODES, budget.max_nodes * 3)
    while queue and meter.reason is None:
        current = queue.popleft()
        level = seen[current]
        if level >= IMPACT_DEPTH:
            if any(e.kind in IMPACT_KINDS for e in graph.inc.get(current, [])):
                meter.stop("depth")
            continue
        for edge in graph.inc.get(current, []):
            if edge.kind not in IMPACT_KINDS:
                continue
            if meter.out_of_time():
                break
            meter.visited += 1
            if meter.visited > budget.max_visited:
                meter.stop("visited")
                break
            edges.append(edge)
            if edge.source not in seen and edge.source in graph.nodes:
                if len(seen) >= max_nodes:
                    meter.stop("nodes")
                    break
                seen[edge.source] = level + 1
                queue.append(edge.source)
    affected = [graph.nodes[i] for i in sorted(seen) if i != ident]
    by_file: dict[str, list[str]] = defaultdict(list)
    for n in affected:
        by_file[n.file_path or "?"].append(n.id)
    groups = [KgGroupV1(key=k, count=len(v), ids=v[:50]) for k, v in sorted(by_file.items())]
    tests = [n.id for n in affected if n.properties.get("is_test")]
    return _result(
        graph,
        "impact",
        meter,
        [seed, *affected],
        edges,
        groups=groups,
        summary={"affected": len(affected), "files": len(groups), "tests": len(tests)},
    )


def overview(
    graph: KgGraph, budget: KgBudgetV1, clock: Callable[[], float] = time.monotonic
) -> KgResultV1:
    meter = _Meter(budget, clock)
    kinds: dict[str, int] = defaultdict(int)
    languages: dict[str, int] = defaultdict(int)
    packages: dict[str, int] = defaultdict(int)
    for n in graph.nodes.values():
        kinds[n.kind] += 1
        languages[n.language or "unknown"] += 1
        directory = (n.file_path or "").rsplit("/", 1)[0] if "/" in (n.file_path or "") else "."
        packages[directory] += 1
    degree = {i: len(graph.out.get(i, [])) + len(graph.inc.get(i, [])) for i in graph.nodes}
    hubs = sorted(degree, key=lambda i: (-degree[i], i))[:HUBS]
    sites = graph.call_sites
    summary: dict[str, str | int | float | bool | None] = {
        **{f"nodes_{k}": v for k, v in sorted(kinds.items())},
        "edges": len(graph.edges),
        "call_sites": sites,
        "call_sites_unresolved": graph.call_sites_without_target,
        "call_sites_ambiguous": graph.call_sites_ambiguous,
        "call_sites_external": graph.call_sites_external,
        "call_unresolved_rate": round(graph.call_sites_without_target / sites, 4) if sites else 0.0,
        "import_sites": graph.import_sites,
        "import_sites_without_target": graph.import_sites_without_target,
        "entrypoints": graph.entrypoints,
        "features": graph.features,
        "session_files_refreshed": graph.overlay_refreshed,
        "session_files_stale": graph.overlay_stale,
        "session_files_removed": graph.overlay_removed,
    }
    groups = [
        *[KgGroupV1(key=f"language:{k}", count=v) for k, v in sorted(languages.items())],
        *[
            KgGroupV1(key=f"package:{k}", count=v)
            for k, v in sorted(packages.items(), key=lambda kv: (-kv[1], kv[0]))[:50]
        ],
    ]
    return _result(
        graph, "overview", meter, [graph.nodes[i] for i in hubs], [], groups=groups, summary=summary
    )


def file_outline(
    graph: KgGraph, path_: str, budget: KgBudgetV1, clock: Callable[[], float] = time.monotonic
) -> KgResultV1:
    meter = _Meter(budget, clock)
    members = sorted(
        (n for n in graph.nodes.values() if n.file_path == path_),
        key=lambda n: (n.range.start_byte if n.range else 0, n.id),
    )
    if len(members) > OUTLINE_LIMIT:
        meter.stop("limit")
        members = members[:OUTLINE_LIMIT]
    nodes = []
    for n in members:
        calls_out = sum(1 for e in graph.out.get(n.id, []) if e.kind == "calls")
        calls_in = sum(1 for e in graph.inc.get(n.id, []) if e.kind == "calls")
        nodes.append(
            n.model_copy(
                update={
                    "properties": {**n.properties, "calls_out": calls_out, "calls_in": calls_in}
                }
            )
        )
    return _result(graph, "file_outline", meter, nodes, [])


def _start(node: KgNodeV1) -> int:
    return node.range.start_byte if node.range is not None else 0


def search(
    graph: KgGraph,
    text_: str,
    kinds: list[str],
    limit: int,
    budget: KgBudgetV1,
    clock: Callable[[], float] = time.monotonic,
) -> KgResultV1:
    """Declarations by name: exact, then prefix, then contains, then qualified name, then path.

    Exact and prefix matches come from a sorted name index; only the looser matches scan, and they scan the
    distinct names (and, last, the paths of what is left), so a large graph answers in milliseconds."""
    meter = _Meter(budget, clock)
    needle = text_.strip().lower()
    allowed = frozenset(kinds)
    by_name, names = graph.name_index()
    candidates: dict[str, int] = {}

    def take(ident: str, rank: int) -> None:
        if ident not in candidates:
            node = graph.nodes[ident]
            if allowed and node.kind not in allowed:
                return
            if node.kind in {"external", "package"} and not allowed:
                return
            candidates[ident] = rank

    for ident in by_name.get(needle, []):
        take(ident, 0)
    start = bisect_left(names, needle)
    for name in names[start:]:
        if not name.startswith(needle):
            break
        for ident in by_name[name]:
            take(ident, 1)
    if len(candidates) < limit + 1:
        for name in names:
            if needle in name:
                for ident in by_name[name]:
                    take(ident, 2)
    if len(candidates) < limit + 1:
        for ident, node in graph.nodes.items():
            if ident in candidates:
                continue
            if needle in node.qualified_name.lower():
                take(ident, 3)
            elif needle in (node.file_path or "").lower():
                take(ident, 4)
    meter.visited = len(candidates)
    ranked = sorted(
        candidates.items(),
        key=lambda item: (
            item[1],
            graph.nodes[item[0]].file_path or "",
            _start(graph.nodes[item[0]]),
            item[0],
        ),
    )
    if len(ranked) > limit:
        meter.stop("limit")
    return _result(graph, "search", meter, [graph.nodes[i] for i, _ in ranked[:limit]], [])


FEATURE_NODES = 300


def _members(node: KgNodeV1) -> int:
    value = node.properties.get("members", 0)
    return value if isinstance(value, int) else 0


def entrypoints(
    graph: KgGraph,
    kinds: list[str],
    budget: KgBudgetV1,
    clock: Callable[[], float] = time.monotonic,
) -> KgResultV1:
    """Every way into the repository, by kind (``http_route``, ``cli``, ``worker`` ...), each with its handler."""
    meter = _Meter(budget, clock)
    wanted = frozenset(kinds)
    found = sorted(
        (
            n
            for n in graph.nodes.values()
            if n.kind == "entrypoint" and (not wanted or n.properties.get("entry_kind") in wanted)
        ),
        key=lambda n: (str(n.properties.get("entry_kind")), n.file_path or "", n.id),
    )
    if len(found) > budget.max_nodes:
        meter.stop("nodes")
        found = found[: budget.max_nodes]
    counts: dict[str, int] = defaultdict(int)
    for n in found:
        counts[str(n.properties.get("entry_kind"))] += 1
    edges = [e for n in found for e in graph.out.get(n.id, []) if e.kind == "enters"]
    handlers = [graph.nodes[e.target] for e in edges if e.target in graph.nodes]
    groups = [KgGroupV1(key=k, count=v) for k, v in sorted(counts.items())]
    return _result(
        graph,
        "entrypoints",
        meter,
        [*found, *handlers],
        edges,
        groups=groups,
        summary={"entrypoints": len(found)},
    )


def feature(
    graph: KgGraph,
    ident: str | None,
    budget: KgBudgetV1,
    clock: Callable[[], float] = time.monotonic,
) -> KgResultV1:
    """With no id, the features and their sizes. With one, a feature's entrypoints, members by file, outside
    dependencies and the tests that call into it."""
    meter = _Meter(budget, clock)
    if ident is None:
        features = [n for n in graph.nodes.values() if n.kind == "feature"]
        sized = sorted(features, key=lambda n: (-_members(n), n.id))
        groups = [KgGroupV1(key=n.name, count=_members(n), ids=[n.id]) for n in sized[:50]]
        return _result(
            graph,
            "feature",
            meter,
            sized[: budget.max_nodes],
            [],
            groups=groups,
            summary={"features": len(features), "entrypoints": graph.entrypoints},
        )
    seed = _node(graph, ident)
    if seed.kind != "feature":
        raise UnknownNodeError(ident)
    belongs = [e for e in graph.inc.get(ident, []) if e.kind == "part_of"]
    entry_edges = [e for e in belongs if graph.nodes[e.source].kind == "entrypoint"]
    member_ids = [e.source for e in belongs if graph.nodes[e.source].kind != "entrypoint"]
    cap = min(FEATURE_NODES, budget.max_nodes * 2)
    if len(member_ids) > cap:
        meter.stop("nodes")
    shown = sorted(member_ids)[:cap]
    members = [graph.nodes[i] for i in shown]
    inside = set(member_ids)
    external: dict[str, int] = defaultdict(int)
    tests: set[str] = set()
    for m in member_ids:
        for e in graph.out.get(m, []):
            if e.resolution == "external" and e.target in graph.nodes:
                external[graph.nodes[e.target].name] += 1
        for e in graph.inc.get(m, []):
            if (
                e.kind == "calls"
                and e.source in graph.nodes
                and graph.nodes[e.source].properties.get("is_test")
                and e.source not in inside
            ):
                tests.add(e.source)
    by_file: dict[str, list[str]] = defaultdict(list)
    for n in members:
        by_file[n.file_path or "?"].append(n.id)
    entry_nodes = [graph.nodes[e.source] for e in entry_edges]
    groups = [
        KgGroupV1(key=f"file:{k}", count=len(v), ids=v[:50]) for k, v in sorted(by_file.items())
    ]
    groups += [
        KgGroupV1(key=f"external:{k}", count=v)
        for k, v in sorted(external.items(), key=lambda kv: (-kv[1], kv[0]))[:20]
    ]
    groups += [KgGroupV1(key="tests", count=len(tests), ids=sorted(tests)[:50])]
    return _result(
        graph,
        "feature",
        meter,
        [seed, *entry_nodes, *members],
        [],
        groups=groups,
        summary={
            "members": len(member_ids),
            "entrypoints": len(entry_nodes),
            "platform": bool(seed.properties.get("platform")),
            "external_dependencies": len(external),
            "tests": len(tests),
        },
    )


def repo_map(
    graph: KgGraph,
    budget_tokens: int,
    focus_paths: list[str],
    focus_symbols: list[str],
    focus_text: str | None,
    budget: KgBudgetV1,
    clock: Callable[[], float] = time.monotonic,
) -> KgResultV1:
    from app.services.knowledge_graph.repo_map import build_repo_map

    meter = _Meter(budget, clock)
    built = build_repo_map(
        graph,
        budget_tokens=budget_tokens,
        focus_paths=focus_paths,
        focus_symbols=focus_symbols,
        focus_text=focus_text,
    )
    if built.truncated:
        meter.stop("limit")
    modules = {n.file_path: n for n in graph.nodes.values() if n.kind == "module"}
    nodes = [modules[f.path] for f in built.files if f.path in modules]
    meter.visited = built.total_files
    result = _result(
        graph,
        "repo_map",
        meter,
        nodes,
        [],
        summary={
            "files_shown": len(built.files),
            "files_total": built.total_files,
            "tokens": built.tokens,
            "budget_tokens": budget_tokens,
            "personalised": built.personalised,
        },
    )
    return result.model_copy(update={"rendered": built.text})
