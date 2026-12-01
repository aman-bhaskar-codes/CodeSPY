# ruff: noqa: E501
"""The knowledge graph read model built from per-file facts (ADR 0013, amended).

The structural analysis stores a code property graph only for a small profile of three languages. The facts
pipeline covers every language, shards large repositories and already stores every symbol, import, base type
and (for Go, Java, Rust and JavaScript) call site. This builds the same read model from those facts: modules,
declarations, ``contains``, ``imports`` (with packages and external modules), ``inherits`` and ``implements``
(by name), and ``calls`` from the call resolution rules.
"""

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

from app.analyzers.graph.analytics import _is_test_path
from app.analyzers.graph.build import FileEntry, resolve_imports
from app.analyzers.graph.call_resolution import resolve_calls
from app.analyzers.graph.entrypoints import detect_entrypoints
from app.analyzers.graph.features import derive_features, slugify
from app.analyzers.graph.index import FILE, PACKAGE
from app.contracts.ast_facts import SymbolFactV1
from app.contracts.knowledge_graph import KgEdgeV1, KgEvidenceV1, KgNodeV1
from app.domain.source_ranges import SourceRangeV1
from app.services.knowledge_graph.ids import encode, module_id, symbol_id
from app.services.knowledge_graph.projection import KgGraph

NODE_KINDS = {"function", "method", "class", "interface", "struct", "enum", "trait"}
MAX_EDGE_TARGETS = 5


@dataclass(frozen=True)
class _Site:
    path: str
    file_id: UUID
    range: SourceRangeV1


def _evidence(site: _Site) -> KgEvidenceV1:
    return KgEvidenceV1(path=site.path, file_id=site.file_id, range=site.range)


def _signature(symbol: SymbolFactV1) -> str:
    """``(a: T, b) -> R`` for a function or method, one line; empty when the facts carry none."""
    if symbol.kind not in {"function", "method"} or symbol.signature is None:
        return ""
    params = ", ".join(
        f"{p.name}: {p.type}" if p.type else p.name for p in symbol.signature.params[:8]
    )
    more = ", ..." if len(symbol.signature.params) > 8 else ""
    line = f"({params}{more})" + (
        f" -> {symbol.signature.return_type}" if symbol.signature.return_type else ""
    )
    return " ".join(line.split())[:160]


def build_from_facts(
    run_id: UUID,
    files: Sequence[FileEntry],
    inventory: Sequence[str] = (),
    manifests: Sequence[FileEntry] = (),
) -> KgGraph:
    graph = KgGraph(run_id)
    ordered = sorted(files, key=lambda f: f.path)
    imports = resolve_imports(ordered, inventory, manifests)
    known_paths = {f.path for f in ordered}
    ids: dict[tuple[str, str], str] = {}  # (path, qualified name) -> node id
    by_name: dict[str, list[str]] = defaultdict(list)  # a type's name -> node ids

    def put(node: KgNodeV1) -> None:
        graph.nodes[node.id] = node

    for entry in ordered:
        mod = module_id(entry.path)
        stem = entry.path.rsplit("/", 1)[-1]
        whole = SourceRangeV1(
            start_byte=0, end_byte=0, start_line=1, end_line=1, start_col=0, end_col=0
        )
        put(
            KgNodeV1(
                id=mod,
                kind="module",
                name=stem,
                qualified_name=entry.path,
                file_path=entry.path,
                range=whole,
                language=entry.language,
                properties={"is_test": _is_test_path(entry.path)},
                evidence=KgEvidenceV1(path=entry.path, file_id=entry.file_id, range=whole),
            )
        )
        for symbol in entry.facts.symbols:
            if symbol.kind not in NODE_KINDS:
                continue
            ident = symbol_id(symbol.qualified_name, entry.path)
            if ident in graph.nodes:
                ident = f"{ident}#{symbol.range.start_line}"
            ids.setdefault((entry.path, symbol.qualified_name), ident)
            if symbol.kind in {"class", "interface", "struct", "enum", "trait"}:
                by_name[symbol.name].append(ident)
            put(
                KgNodeV1(
                    id=ident,
                    kind=symbol.kind,  # type: ignore[arg-type]
                    name=symbol.name,
                    qualified_name=symbol.qualified_name,
                    file_path=entry.path,
                    range=symbol.range,
                    language=entry.language,
                    properties={
                        "is_test": _is_test_path(entry.path),
                        "exported": symbol.exported,
                        **({"visibility": symbol.visibility} if symbol.visibility else {}),
                        **({"signature": _signature(symbol)} if _signature(symbol) else {}),
                    },
                    evidence=KgEvidenceV1(
                        path=entry.path, file_id=entry.file_id, range=symbol.range
                    ),
                )
            )

    def edge(
        source: str,
        target: str,
        kind: str,
        resolution: str,
        basis: str,
        site: _Site,
        **props: object,
    ) -> None:
        graph.add(
            KgEdgeV1(
                source=source,
                target=target,
                kind=kind,  # type: ignore[arg-type]
                resolution=resolution,  # type: ignore[arg-type]
                basis=basis,  # type: ignore[arg-type]
                evidence=_evidence(site),
                properties={
                    k: v for k, v in props.items() if isinstance(v, (str, int, float, bool))
                },
            )
        )

    external_nodes: dict[str, str] = {}

    def external(module: str, language: str, site: _Site) -> str:
        ident = encode("ext", language, module[:256])
        if ident not in external_nodes:
            external_nodes[ident] = ident
            put(
                KgNodeV1(
                    id=ident,
                    kind="external",
                    name=module[:256],
                    qualified_name=module[:256],
                    language=language,
                    evidence=_evidence(site),
                )
            )
        return ident

    package_nodes: dict[str, str] = {}

    def package(directory: str, site: _Site) -> str:
        ident = encode("pkg", directory or ".")
        if ident not in package_nodes:
            package_nodes[ident] = ident
            put(
                KgNodeV1(
                    id=ident,
                    kind="package",
                    name=(directory.rsplit("/", 1)[-1] or ".") if directory else ".",
                    qualified_name=directory or ".",
                    file_path=directory or None,
                    evidence=_evidence(site),
                )
            )
        return ident

    # containment: top-level declarations belong to their module, members to their container
    for entry in ordered:
        for symbol in entry.facts.symbols:
            if symbol.kind not in NODE_KINDS:
                continue
            child = ids[(entry.path, symbol.qualified_name)]
            parent = (
                ids.get((entry.path, symbol.container))
                if symbol.container
                else module_id(entry.path)
            )
            if parent is None or parent == child:
                parent = module_id(entry.path)
            edge(
                parent,
                child,
                "contains",
                "resolved",
                "observed",
                _Site(entry.path, entry.file_id, symbol.range),
            )

    # imports: a file imports another file, a package, or something external
    for entry, position, outcome, module in imports.found:
        imp = entry.facts.imports[position]
        if imp.type_only:
            continue
        site = _Site(entry.path, entry.file_id, imp.range)
        source = module_id(entry.path)
        if outcome.resolution == "external":
            edge(
                source,
                external(outcome.external or module, entry.language, site),
                "imports",
                "external",
                "derived",
                site,
                module=module[:200],
            )
        elif outcome.resolution in {"resolved", "ambiguous"}:
            targets = []
            for t in outcome.targets[:MAX_EDGE_TARGETS]:
                if t.startswith(FILE) and t[len(FILE) :] in known_paths:
                    targets.append(module_id(t[len(FILE) :]))
                elif t.startswith(PACKAGE):
                    targets.append(package(t[len(PACKAGE) :].removeprefix("."), site))
            for target in targets:
                if target != source:
                    edge(
                        source,
                        target,
                        "imports",
                        outcome.resolution,
                        "derived" if outcome.resolution == "resolved" else "inferred",
                        site,
                        module=module[:200],
                        candidates=len(targets),
                    )
        else:
            graph.import_sites_without_target += 1
    graph.import_sites = len(imports.found)

    # inheritance: base and implemented types by name (the type's own package first, then the repository)
    for entry in ordered:
        for symbol in entry.facts.symbols:
            if symbol.kind not in NODE_KINDS:
                continue
            owner = ids[(entry.path, symbol.qualified_name)]
            for kind, names in (("inherits", symbol.bases), ("implements", symbol.implements)):
                for raw in names:
                    base = (
                        raw.split("<", 1)[0]
                        .rsplit(".", 1)[-1]
                        .rsplit("::", 1)[-1]
                        .strip()
                        .lstrip("*")
                    )
                    found = [i for i in by_name.get(base, []) if i != owner]
                    if not found:
                        continue
                    same_file = [i for i in found if graph.nodes[i].file_path == entry.path]
                    pool = same_file or found
                    if len(pool) > MAX_EDGE_TARGETS:
                        continue
                    for target in pool:
                        edge(
                            owner,
                            target,
                            kind,
                            "resolved" if len(pool) == 1 else "ambiguous",
                            "inferred",
                            _Site(entry.path, entry.file_id, symbol.range),
                            via=raw[:200],
                        )

    # calls
    external_seen: set[tuple[str, str]] = set()
    by_file = {e.path: e for e in ordered}
    for call in resolve_calls(ordered, imports):
        entry = by_file[call.path]
        graph.call_sites += 1
        site = _Site(call.path, entry.file_id, call.range)
        owner = (ids.get((call.path, call.caller)) if call.caller else None) or module_id(call.path)
        if call.resolution == "external":
            graph.call_sites_external += 1
            key = (owner, call.external or "")
            if key in external_seen:
                continue
            external_seen.add(key)
            edge(
                owner,
                external(call.external or "external", entry.language, site),
                "calls",
                "external",
                "derived",
                site,
                line=call.range.start_line,
            )
            continue
        if call.resolution == "unresolved":
            graph.call_sites_without_target += 1
            continue
        if call.resolution == "ambiguous":
            graph.call_sites_ambiguous += 1
        for hit in call.targets:
            target_id = ids.get((hit.path, hit.qualified_name))
            if target_id is None:
                continue
            edge(
                owner, target_id, "calls", call.resolution, call.basis, site,
                line=call.range.start_line, candidates=len(call.targets), callee=call.callee,
            )  # fmt: skip

    _entrypoints_and_features(graph, ordered, ids, edge)
    return graph


def _entrypoints_and_features(graph, ordered, ids, edge) -> None:  # type: ignore[no-untyped-def]
    """Entrypoints become nodes that ``enter`` their handler; their groups become features with ``part_of`` members."""
    by_name: dict[tuple[str, str], list[str]] = defaultdict(list)
    for (path, qualified), ident in ids.items():
        by_name[(path, qualified.rsplit(".", 1)[-1])].append(ident)
    found = detect_entrypoints(ordered)
    seeds: dict[str, list[str]] = defaultdict(list)
    seed_site: dict[str, str] = {}
    files = {e.path: e for e in ordered}
    for item in found:
        ident = encode("entry", item.kind, item.key)
        node = KgNodeV1(
            id=ident,
            kind="entrypoint",
            name=item.name,
            qualified_name=item.name,
            file_path=item.path,
            range=item.range,
            language=files[item.path].language if item.path in files else None,
            properties={"entry_kind": item.kind, "group": item.group, **item.properties},
            evidence=KgEvidenceV1(
                path=item.path, file_id=files[item.path].file_id, range=item.range
            ),
        )
        graph.nodes[ident] = node
        graph.entrypoints += 1
        target = None
        basis = "observed"
        if item.handler:
            target = ids.get((item.path, item.handler))
            if target is None:
                candidates = by_name.get((item.path, item.handler.rsplit(".", 1)[-1]), [])
                target = candidates[0] if len(candidates) == 1 else None
                basis = "derived"
        if target is None:
            target, basis = module_id(item.path), "inferred"
        site = _Site(item.path, files[item.path].file_id, item.range)
        edge(ident, target, "enters", "resolved", basis, site, entry_kind=item.kind)
        seeds[item.group].append(target)
        seed_site.setdefault(item.group, ident)
    if not seeds:
        return

    def successors(node: str):  # type: ignore[no-untyped-def]
        return [
            e.target
            for e in graph.out.get(node, [])
            if e.kind == "calls" and e.resolution != "external"
        ]

    for feature in derive_features(seeds, successors):
        ident = encode("feat", feature.slug)
        first = seed_site.get(feature.groups[0]) if not feature.platform else None
        first_node = graph.nodes.get(first) if first else None
        evidence = (
            first_node.evidence
            if first_node is not None
            else next(iter(graph.nodes.values())).evidence
        )
        graph.nodes[ident] = KgNodeV1(
            id=ident,
            kind="feature",
            name=feature.slug,
            qualified_name=feature.slug,
            properties={
                "platform": feature.platform,
                "members": len(feature.members),
                "groups": ",".join(feature.groups)[:200],
            },
            evidence=evidence,
        )
        graph.features += 1
        for member, hops in feature.members.items():
            if member not in graph.nodes:
                continue
            node = graph.nodes[member]
            graph.add(
                KgEdgeV1(
                    source=member,
                    target=ident,
                    kind="part_of",
                    resolution="resolved",
                    basis="derived",
                    evidence=evidence if node.evidence.path is None else node.evidence,
                    properties={"hops": hops, "seeds": ",".join(feature.groups)[:200]},
                )
            )
    # an entrypoint is part of the feature its group seeded
    for ident_, node in list(graph.nodes.items()):
        if node.kind != "entrypoint":
            continue
        owner = encode("feat", slugify(str(node.properties.get("group", "root"))))
        if owner in graph.nodes:
            graph.add(
                KgEdgeV1(
                    source=ident_,
                    target=owner,
                    kind="part_of",
                    resolution="resolved",
                    basis="derived",
                    evidence=node.evidence,
                    properties={"seed": True},
                )
            )
