"""Bounded one-hop expansion of ranked evidence from a scoped knowledge graph."""

from itertools import islice

from app.contracts.knowledge_graph import KgEdgeV1, KgNodeV1
from app.services.knowledge_graph.projection import KgGraph

DIRECT_LIMIT = 5
RESULT_LIMIT = 8
EDGE_LIMIT_PER_DIRECTION = 24
KINDS = frozenset({"calls", "imports", "tests"})


def graph_neighbors(graph: KgGraph, seeds: list[str]) -> list[tuple[KgNodeV1, KgEdgeV1, int]]:
    """Return at most three distinct neighbors with their edge and originating rank."""
    direct = seeds[:DIRECT_LIMIT]
    seen = set(direct)
    neighbors: list[tuple[KgNodeV1, KgEdgeV1, int]] = []
    for rank, seed in enumerate(direct, 1):
        source = graph.nodes.get(seed)
        if source is None or source.stale:
            continue
        edges = [
            *islice(graph.out.get(seed, ()), EDGE_LIMIT_PER_DIRECTION),
            *islice(graph.inc.get(seed, ()), EDGE_LIMIT_PER_DIRECTION),
        ]
        for edge in edges:
            if edge.kind not in KINDS or edge.resolution != "resolved":
                continue
            other = edge.target if edge.source == seed else edge.source
            node = graph.nodes.get(other)
            if other in seen or node is None or node.stale or not node.file_path or not node.range:
                continue
            seen.add(other)
            neighbors.append((node, edge, rank))
            if len(neighbors) == RESULT_LIMIT - DIRECT_LIMIT:
                return neighbors
    return neighbors
