# ruff: noqa: E501
"""Turns a published run's stored graph into the read model, in memory, for one query.

The stored graph has declaration nodes (module, class, function, method), site nodes (call, import)
and three edge kinds. The read model hides the sites: a call site becomes a ``calls`` edge from the
declaration that contains it to each candidate it may reach, and an import site becomes an ``imports``
edge from its module. One candidate is ``resolved``; several are ``ambiguous`` (the edge says how many);
a site with none leaves no edge and is counted instead, so the overview can state how much was left
unresolved.
"""

from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from app.analyzers.graph.analytics import _is_test_path
from app.contracts.knowledge_graph import (
    DECLARATION_KINDS,
    KgEdgeV1,
    KgEvidenceV1,
    KgNodeV1,
)
from app.domain.source_ranges import SourceRangeV1
from app.services.knowledge_graph.ids import module_id, symbol_id


@dataclass(frozen=True)
class RawNode:
    local_id: UUID
    file_id: UUID
    path: str
    language: str | None
    node_kind: str
    symbol_name: str
    qualified_name: str
    start_byte: int
    end_byte: int
    start_line: int
    end_line: int
    start_col: int
    end_col: int
    attributes: dict[str, Any]

    def range(self) -> SourceRangeV1:
        return SourceRangeV1(
            start_byte=self.start_byte,
            end_byte=self.end_byte,
            start_line=self.start_line,
            end_line=max(self.end_line, self.start_line),
            start_col=self.start_col,
            end_col=self.end_col,
        )


@dataclass(frozen=True)
class RawEdge:
    source: UUID
    target: UUID
    edge_kind: str
    evidence_id: UUID


@dataclass
class KgGraph:
    run_id: UUID
    nodes: dict[str, KgNodeV1] = field(default_factory=dict)
    ids_by_local: dict[UUID, str] = field(default_factory=dict)
    edges: list[KgEdgeV1] = field(default_factory=list)
    out: dict[str, list[KgEdgeV1]] = field(default_factory=lambda: defaultdict(list))
    inc: dict[str, list[KgEdgeV1]] = field(default_factory=lambda: defaultdict(list))
    call_sites: int = 0
    call_sites_without_target: int = 0
    call_sites_ambiguous: int = 0
    call_sites_external: int = 0
    import_sites: int = 0
    import_sites_without_target: int = 0
    entrypoints: int = 0
    features: int = 0
    overlay_refreshed: int = 0
    #: Built on first use: lower-cased name -> node ids, with the names sorted for prefix lookups.
    _names: tuple[dict[str, list[str]], list[str]] | None = field(default=None, repr=False)
    #: Built on first use by the repository map: the file graph's weighted edges.
    _file_edges: dict[tuple[str, str], float] | None = field(default=None, repr=False)
    overlay_stale: int = 0
    overlay_removed: int = 0

    def name_index(self) -> tuple[dict[str, list[str]], list[str]]:
        if self._names is None:
            by_name: dict[str, list[str]] = {}
            for ident, node in self.nodes.items():
                by_name.setdefault(node.name.lower(), []).append(ident)
            self._names = (by_name, sorted(by_name))
        return self._names

    def add(self, edge: KgEdgeV1) -> None:
        self.edges.append(edge)
        self.out[edge.source].append(edge)
        self.inc[edge.target].append(edge)


def build(run_id: UUID, raw_nodes: list[RawNode], raw_edges: list[RawEdge]) -> KgGraph:
    graph = KgGraph(run_id)
    by_local: dict[UUID, RawNode] = {n.local_id: n for n in raw_nodes}
    kg_id: dict[UUID, str] = {}
    module_of_file: dict[UUID, str] = {}
    for n in sorted(raw_nodes, key=lambda n: (n.path, n.start_byte, n.qualified_name)):
        if n.node_kind not in DECLARATION_KINDS:
            continue
        ident = (
            module_id(n.path) if n.node_kind == "module" else symbol_id(n.qualified_name, n.path)
        )
        if ident in graph.nodes:  # an overload or a redefinition: keep both, told apart by position
            ident = f"{ident}#{n.start_line}"
        kg_id[n.local_id] = ident
        graph.ids_by_local[n.local_id] = ident
        if n.node_kind == "module":
            module_of_file[n.file_id] = ident
        graph.nodes[ident] = KgNodeV1(
            id=ident,
            kind=n.node_kind,  # type: ignore[arg-type]
            name=n.symbol_name,
            qualified_name=n.qualified_name,
            file_path=n.path,
            range=n.range(),
            language=n.language,
            properties={
                "is_test": _is_test_path(n.path),
                **{
                    k: v
                    for k, v in n.attributes.items()
                    if isinstance(v, (str, int, float, bool)) and k != "semantic_key"
                },
            },
            evidence=KgEvidenceV1(path=n.path, file_id=n.file_id, range=n.range()),
        )
    parent: dict[UUID, UUID] = {}
    candidates: dict[UUID, list[tuple[UUID, UUID]]] = defaultdict(
        list
    )  # call site -> (target, evidence)
    imports: dict[UUID, list[tuple[UUID, UUID]]] = defaultdict(list)
    for e in raw_edges:
        if e.edge_kind == "AST_CHILD":
            parent[e.target] = e.source
        elif e.edge_kind == "CALLS_CANDIDATE":
            candidates[e.source].append((e.target, e.evidence_id))
        elif e.edge_kind == "IMPORTS":
            imports[e.source].append((e.target, e.evidence_id))

    def declaration_above(local: UUID) -> UUID | None:
        seen = 0
        current: UUID | None = local
        while current is not None and seen < 64:
            node = by_local.get(current)
            if node is not None and node.node_kind in DECLARATION_KINDS:
                return current
            current = parent.get(current)
            seen += 1
        return None

    for e in raw_edges:
        if e.edge_kind != "AST_CHILD" or e.source not in kg_id or e.target not in kg_id:
            continue
        child = by_local[e.target]
        graph.add(
            KgEdgeV1(
                source=kg_id[e.source],
                target=kg_id[e.target],
                kind="contains",
                resolution="resolved",
                basis="observed",
                evidence=KgEvidenceV1(
                    path=child.path,
                    file_id=child.file_id,
                    range=child.range(),
                    evidence_id=e.evidence_id,
                ),
            )
        )

    def site_edges(site: RawNode, owner: str, targets: list[tuple[UUID, UUID]], kind: str) -> int:
        real = [(t, ev) for t, ev in targets if t in kg_id]
        count = len(real)
        for target, evidence_id in real:
            graph.add(
                KgEdgeV1(
                    source=owner,
                    target=kg_id[target],
                    kind=kind,  # type: ignore[arg-type]
                    resolution="resolved" if count == 1 else "ambiguous",
                    basis="derived" if count == 1 else "inferred",
                    evidence=KgEvidenceV1(
                        path=site.path,
                        file_id=site.file_id,
                        range=site.range(),
                        evidence_id=evidence_id,
                    ),
                    properties={"line": site.start_line, "candidates": count},
                )
            )
        return count

    for n in raw_nodes:
        if n.node_kind == "call":
            graph.call_sites += 1
            above = declaration_above(parent.get(n.local_id, n.local_id))
            owner = kg_id.get(above) if above is not None else module_of_file.get(n.file_id)
            count = site_edges(n, owner, candidates.get(n.local_id, []), "calls") if owner else 0
            if count == 0:
                graph.call_sites_without_target += 1
            elif count > 1:
                graph.call_sites_ambiguous += 1
        elif n.node_kind == "import":
            graph.import_sites += 1
            module = module_of_file.get(n.file_id)
            count = site_edges(n, module, imports.get(n.local_id, []), "imports") if module else 0
            if count == 0:
                graph.import_sites_without_target += 1
    return graph
