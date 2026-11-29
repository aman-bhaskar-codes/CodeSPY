"""A small synthetic stored graph (declarations, call and import sites) for the graph tests."""

from uuid import UUID, uuid5

from app.services.knowledge_graph.projection import KgGraph, RawEdge, RawNode, build

NS = UUID("00000000-0000-4000-8000-0000000000aa")
RUN = UUID("00000000-0000-4000-8000-0000000000bb")


def uid(name: str) -> UUID:
    return uuid5(NS, name)


class Builder:
    def __init__(self) -> None:
        self.nodes: list[RawNode] = []
        self.edges: list[RawEdge] = []
        self._byte = 0

    def node(self, key: str, kind: str, path: str, qualified: str, *, line: int = 1) -> UUID:
        self._byte += 10
        n = RawNode(
            local_id=uid(key),
            file_id=uid("file:" + path),
            path=path,
            language="python",
            node_kind=kind,
            symbol_name=qualified.rsplit(".", 1)[-1],
            qualified_name=qualified,
            start_byte=self._byte,
            end_byte=self._byte + 5,
            start_line=line,
            end_line=line,
            start_col=0,
            end_col=5,
            attributes={"semantic_key": key},
        )
        self.nodes.append(n)
        return n.local_id

    def child(self, parent: UUID, child: UUID) -> None:
        self.edges.append(RawEdge(parent, child, "AST_CHILD", uid(f"ev:{parent}:{child}")))

    def calls(self, site: UUID, *targets: UUID) -> None:
        for t in targets:
            self.edges.append(RawEdge(site, t, "CALLS_CANDIDATE", uid(f"ev:{site}:{t}")))

    def imports(self, site: UUID, *targets: UUID) -> None:
        for t in targets:
            self.edges.append(RawEdge(site, t, "IMPORTS", uid(f"ev:{site}:{t}")))

    def graph(self) -> KgGraph:
        return build(RUN, self.nodes, self.edges)


def sample() -> tuple[KgGraph, dict[str, UUID]]:
    """pkg/a.py: class C with method m; f() calls g (one candidate) and h (two); imports pkg/b.py.
    pkg/b.py: g, h1, h2.  tests/test_a.py: test_f() calls f."""
    b = Builder()
    k: dict[str, UUID] = {}
    k["A"] = b.node("A", "module", "pkg/a.py", "pkg.a", line=1)
    k["B"] = b.node("B", "module", "pkg/b.py", "pkg.b", line=1)
    k["T"] = b.node("T", "module", "tests/test_a.py", "tests.test_a", line=1)
    k["C"] = b.node("C", "class", "pkg/a.py", "pkg.a.C", line=3)
    k["m"] = b.node("m", "method", "pkg/a.py", "pkg.a.C.m", line=4)
    k["f"] = b.node("f", "function", "pkg/a.py", "pkg.a.f", line=9)
    k["g"] = b.node("g", "function", "pkg/b.py", "pkg.b.g", line=2)
    k["h1"] = b.node("h1", "function", "pkg/b.py", "pkg.b.h", line=5)
    k["h2"] = b.node("h2", "function", "pkg/b.py", "pkg.b.h", line=8)  # a redefinition
    k["test_f"] = b.node("test_f", "function", "tests/test_a.py", "tests.test_a.test_f", line=2)
    for parent, child in [
        ("A", "C"),
        ("C", "m"),
        ("A", "f"),
        ("B", "g"),
        ("B", "h1"),
        ("B", "h2"),
        ("T", "test_f"),
    ]:
        b.child(k[parent], k[child])
    k["call_g"] = b.node("call_g", "call", "pkg/a.py", "g", line=10)
    k["call_h"] = b.node("call_h", "call", "pkg/a.py", "h", line=11)
    k["call_x"] = b.node(
        "call_x", "call", "pkg/a.py", "print", line=12
    )  # reaches nothing in the repository
    k["call_f"] = b.node("call_f", "call", "tests/test_a.py", "f", line=3)
    k["imp"] = b.node("imp", "import", "pkg/a.py", "pkg.b", line=1)
    for site, owner in [
        ("call_g", "f"),
        ("call_h", "f"),
        ("call_x", "f"),
        ("call_f", "test_f"),
        ("imp", "A"),
    ]:
        b.child(k[owner], k[site])
    b.calls(k["call_g"], k["g"])
    b.calls(k["call_h"], k["h1"], k["h2"])
    b.calls(k["call_f"], k["f"])
    b.imports(k["imp"], k["B"])
    return b.graph(), k
