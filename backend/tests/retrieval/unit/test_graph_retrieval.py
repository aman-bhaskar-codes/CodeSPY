from uuid import uuid4

from app.contracts.knowledge_graph import KgEdgeV1, KgEvidenceV1, KgNodeV1
from app.domain.source_ranges import SourceRangeV1
from app.services.graph_retrieval import graph_neighbors
from app.services.knowledge_graph.projection import KgGraph


def test_neighbors_are_bounded_to_resolved_fresh_one_hop_edges():
    graph = KgGraph(uuid4())
    span = SourceRangeV1(
        start_byte=0, end_byte=10, start_line=1, end_line=2, start_col=0, end_col=1
    )
    evidence = KgEvidenceV1()
    for name in ("seed", "caller", "test", "stale", "ambiguous", "second_hop", "fourth", "fifth"):
        graph.nodes[name] = KgNodeV1(
            id=name,
            kind="function",
            name=name,
            qualified_name=name,
            file_path=f"{name}.py",
            range=span,
            stale=name == "stale",
            evidence=evidence,
        )
    for source, target, kind, resolution in (
        ("caller", "seed", "calls", "resolved"),
        ("seed", "stale", "imports", "resolved"),
        ("seed", "ambiguous", "imports", "ambiguous"),
        ("seed", "test", "tests", "resolved"),
        ("caller", "second_hop", "calls", "resolved"),
        ("seed", "fourth", "calls", "resolved"),
        ("seed", "fifth", "calls", "resolved"),
    ):
        graph.add(
            KgEdgeV1(
                source=source,
                target=target,
                kind=kind,
                resolution=resolution,
                basis="observed",
                evidence=evidence,
            )
        )
    results = graph_neighbors(graph, ["seed", "fourth", "test"])
    assert [(node.id, edge.kind, rank) for node, edge, rank in results] == [
        ("fifth", "calls", 1),
        ("caller", "calls", 1),
    ]
