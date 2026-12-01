# ruff: noqa: E501
"""Personalised PageRank by power iteration. Pure, deterministic, no dependency."""

from collections.abc import Mapping, Sequence

DAMPING = 0.85
TOLERANCE = 1e-9
MAX_ITERATIONS = 100


def pagerank(
    nodes: Sequence[str],
    edges: Mapping[tuple[str, str], float],
    personalization: Mapping[str, float] | None = None,
    *,
    damping: float = DAMPING,
    tolerance: float = TOLERANCE,
    max_iterations: int = MAX_ITERATIONS,
) -> dict[str, float]:
    """Rank ``nodes`` by the walk that follows weighted ``edges`` and, with probability ``1 - damping``, jumps to a
    node chosen by ``personalization`` (uniform when none). A node with no way out jumps the same way, so rank is
    never lost. Edges whose ends are not in ``nodes`` are ignored. Scores sum to 1; the result depends only on the
    inputs, not on the order they are given in."""
    ordered = sorted(set(nodes))
    n = len(ordered)
    if n == 0:
        return {}
    known = set(ordered)
    jump = dict.fromkeys(ordered, 0.0)
    if personalization:
        total = sum(w for node, w in personalization.items() if node in known and w > 0)
        if total > 0:
            for node, w in personalization.items():
                if node in known and w > 0:
                    jump[node] = w / total
    if sum(jump.values()) == 0:
        jump = dict.fromkeys(ordered, 1.0 / n)
    out: dict[str, list[tuple[str, float]]] = {node: [] for node in ordered}
    weight_out = dict.fromkeys(ordered, 0.0)
    for (a, b), w in sorted(edges.items()):
        if a in known and b in known and w > 0:
            out[a].append((b, w))
            weight_out[a] += w
    rank = dict(jump)
    for _ in range(max_iterations):
        spread = dict.fromkeys(ordered, 0.0)
        dangling = 0.0
        for node in ordered:
            if weight_out[node] == 0:
                dangling += rank[node]
                continue
            share = rank[node] / weight_out[node]
            for target, w in out[node]:
                spread[target] += share * w
        updated = {
            node: (1 - damping) * jump[node] + damping * (spread[node] + dangling * jump[node])
            for node in ordered
        }
        change = sum(abs(updated[node] - rank[node]) for node in ordered)
        rank = updated
        if change < tolerance:
            break
    return rank
