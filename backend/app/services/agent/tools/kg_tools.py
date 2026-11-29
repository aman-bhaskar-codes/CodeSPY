# ruff: noqa: E501
"""Read-only tools over the repository knowledge graph (ADR 0013): search, symbol, neighbours, path, impact,
overview and evidence. Output is compact text with stable ids and a resolution mark on every edge, capped at
8 KB; every node line carries a source range the model can cite."""

import re
from collections.abc import Callable, Sequence
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field

from app.contracts.agent_events import EvidenceRef, SourceRangeProvenance
from app.contracts.agent_tools import AgentToolArgs, AgentToolResultV1
from app.contracts.knowledge_graph import (
    KgEdgeKind,
    KgEdgeV1,
    KgEntrypointsQueryV1,
    KgFeatureQueryV1,
    KgImpactQueryV1,
    KgNeighborsQueryV1,
    KgNodeKind,
    KgNodeV1,
    KgOverviewQueryV1,
    KgPathQueryV1,
    KgRepoMapQueryV1,
    KgResultV1,
    KgSearchQueryV1,
    KgSymbolQueryV1,
)
from app.domain.errors import ScopeViolation
from app.services.agent.tools.base import Tool, ToolContext, fail, succeed
from app.services.agent.tools.text import evidence_id, is_sensitive
from app.services.knowledge_graph.service import NoPublishedGraphError
from app.services.knowledge_graph.store import GraphTooLargeError

OUTPUT_CAP = 8 * 1024
MARKS = "  marks: ? several candidates, ~ guessed by name, ↗ outside the repository"
NODE_ID = Annotated[str, Field(min_length=1, max_length=2048)]


def _mark(edge: KgEdgeV1) -> str:
    if edge.resolution == "external":
        return "↗"
    if edge.resolution == "ambiguous":
        return "?"
    if edge.basis == "inferred":
        return "~"
    return ""


def _where(node: KgNodeV1) -> str:
    if node.file_path and node.range:
        return f"{node.file_path}:{node.range.start_line}"
    return node.file_path or "(outside the repository)"


def _line(node: KgNodeV1) -> str:
    note = (
        "  [stale: this file changed in the session and could not be re-read; read it]"
        if node.stale
        else f"  [{node.properties['overlay']} in this session]"
        if node.properties.get("overlay")
        else ""
    )
    return f"{node.kind} {node.qualified_name or node.name}  {_where(node)}  id={node.id}{note}"


def _evidence(nodes: Sequence[KgNodeV1], edges: Sequence[KgEdgeV1] = ()) -> list[EvidenceRef]:
    seen: dict[str, EvidenceRef] = {}
    items: list[KgNodeV1 | KgEdgeV1] = [*nodes, *edges]
    for item in items:
        ev = item.evidence
        if not ev.path or not ev.range or is_sensitive(ev.path):
            continue
        ident = (
            f"ev-{ev.evidence_id}"
            if ev.evidence_id
            else evidence_id("kg", ev.path, ev.range.start_line, ev.range.end_line)
        )
        if ident not in seen:
            seen[ident] = EvidenceRef(
                evidence_id=ident,
                provenance=SourceRangeProvenance(
                    path=ev.path,
                    start_line=ev.range.start_line,
                    end_line=max(ev.range.end_line, ev.range.start_line),
                ),
            )
    return list(seen.values())[:50]


def _capped(lines: list[str], hint: str) -> tuple[str, bool]:
    out, size = [], 0
    for i, line in enumerate(lines):
        size += len(line.encode()) + 1
        if size > OUTPUT_CAP:
            out.append(f"... {len(lines) - i} more lines not shown. {hint}")
            return "\n".join(out), True
        out.append(line)
    return "\n".join(out), False


def _origin(result: KgResultV1) -> str:
    return f"[from the {'structural analysis' if result.source == 'structural' else 'file facts'}]"


async def _ask(ctx: ToolContext, query) -> KgResultV1 | AgentToolResultV1:  # type: ignore[no-untyped-def]
    if ctx.graph is None:
        return fail(
            "unavailable", "no_graph", "The knowledge graph is not available for this session."
        )
    try:
        return await ctx.graph.query(query)
    except NoPublishedGraphError:
        return fail(
            "unavailable",
            "no_graph",
            "This repository has no analysis yet, so there is no graph. Use grep and read_file.",
        )
    except GraphTooLargeError:
        return fail(
            "unavailable",
            "graph_too_large",
            "This repository is too large for the graph. Use grep and read_file.",
        )
    except ScopeViolation:
        return fail(
            "invalid",
            "unknown_node",
            "No such node. Find ids with kg_search; an id looks like sym:name@path.",
        )


def _result(
    content: str,
    summary: str,
    result: KgResultV1,
    cut: bool,
    nodes: Sequence[KgNodeV1],
    edges: Sequence[KgEdgeV1] = (),
) -> AgentToolResultV1:
    return succeed(
        content,
        summary=summary,
        partial=cut or result.truncated,
        evidence=_evidence(nodes, edges),
        data={"source": result.source},
    )


class KgSearchArgs(AgentToolArgs):
    query: Annotated[str, Field(min_length=1, max_length=200)]
    kinds: list[KgNodeKind] = Field(default_factory=list, max_length=10)
    limit: Annotated[int, Field(ge=1, le=30)] = 15


class KgSearch(Tool):
    name = "kg_search"
    description = (
        "Find declarations (functions, methods, classes, modules) by name or path in the repository's knowledge graph. "
        "Use it instead of grep when you want where something is DEFINED and its stable id for kg_symbol, kg_neighbors, "
        "kg_path or kg_impact. query is a name, part of a name or a path; kinds optionally narrows (function, method, class, "
        "module...); limit is at most 30. Ranked exact name, then prefix, then contains, then path. Does not search text inside files."
    )
    args_model = KgSearchArgs

    async def run(self, ctx: ToolContext, args: KgSearchArgs) -> AgentToolResultV1:
        found = await _ask(
            ctx, KgSearchQueryV1(text=args.query, kinds=args.kinds, limit=args.limit)
        )
        if isinstance(found, AgentToolResultV1):
            return found
        nodes = [n for n in found.nodes if not (n.file_path and is_sensitive(n.file_path))]
        body, cut = _capped(
            [_line(n) for n in nodes] or ["no declaration matches"],
            "Narrow the query or pass kinds.",
        )
        return _result(
            f"{_origin(found)}\n{body}",
            f"{len(nodes)} matches for {args.query[:60]!r}",
            found,
            cut,
            nodes,
        )


class KgSymbolArgs(AgentToolArgs):
    id: NODE_ID


class KgSymbol(Tool):
    name = "kg_symbol"
    description = (
        "Describe one declaration from its id (from kg_search): where it is, what contains it, its top callers and callees "
        "(10 each), and the tests that call it. Use it instead of reading the file when you only need who uses a function and what it uses. "
        "id is the id kg_search printed. Marks: ? several candidates, ~ guessed by name, ↗ outside the repository."
    )
    args_model = KgSymbolArgs

    async def run(self, ctx: ToolContext, args: KgSymbolArgs) -> AgentToolResultV1:
        found = await _ask(ctx, KgSymbolQueryV1(id=args.id))
        if isinstance(found, AgentToolResultV1):
            return found
        node = found.nodes[0]
        by_id = {n.id: n for n in found.nodes}
        lines = [_line(node)]
        sections: tuple[tuple[str, Callable[[KgEdgeV1], bool]], ...] = (
            ("callers", lambda e: e.target == node.id and e.kind == "calls"),
            ("callees", lambda e: e.source == node.id and e.kind == "calls"),
            ("contains", lambda e: e.source == node.id and e.kind == "contains"),
            ("contained in", lambda e: e.target == node.id and e.kind == "contains"),
        )
        for title, pick in sections:
            edges = [e for e in found.edges if pick(e)][:10]
            if not edges:
                continue
            lines.append(f"{title}:")
            for e in edges:
                other = by_id.get(e.source if e.target == node.id else e.target)
                if other is not None:
                    lines.append(
                        f"  {_mark(e)}{other.qualified_name or other.name}  {_where(other)}  id={other.id}"
                    )
        tests = [
            by_id[e.source]
            for e in found.edges
            if e.target == node.id
            and e.kind == "calls"
            and e.source in by_id
            and by_id[e.source].properties.get("is_test")
        ]
        if tests:
            lines.append("tests: " + ", ".join(t.name for t in tests[:10]))
        lines.append(MARKS)
        body, cut = _capped(lines, "Use kg_neighbors for the rest.")
        return _result(
            f"{_origin(found)}\n{body}",
            f"{node.kind} {node.name}",
            found,
            cut,
            found.nodes,
            found.edges,
        )


class KgNeighborsArgs(AgentToolArgs):
    id: NODE_ID
    edge_kinds: list[KgEdgeKind] = Field(default_factory=list, max_length=14)
    direction: Literal["out", "in", "both"] = "both"
    depth: Annotated[int, Field(ge=1, le=3)] = 1


class KgNeighbors(Tool):
    name = "kg_neighbors"
    description = (
        "Walk the graph around a declaration as an indented tree: what it calls (direction out), what calls it (in), what "
        "it contains or imports. Use it to follow control flow or dependencies across files without reading them. id from "
        "kg_search; edge_kinds optionally narrows (calls, imports, contains, inherits, implements); depth up to 3; the "
        "answer is capped at 200 nodes. Marks: ? several candidates, ~ guessed by name, ↗ outside the repository."
    )
    args_model = KgNeighborsArgs

    async def run(self, ctx: ToolContext, args: KgNeighborsArgs) -> AgentToolResultV1:
        found = await _ask(
            ctx,
            KgNeighborsQueryV1(
                id=args.id, edge_kinds=args.edge_kinds, direction=args.direction, depth=args.depth
            ),
        )
        if isinstance(found, AgentToolResultV1):
            return found
        by_id = {n.id: n for n in found.nodes}
        seed = found.nodes[0]
        out: dict[str, list[tuple[KgEdgeV1, str]]] = {}
        for e in found.edges:
            if args.direction in ("out", "both"):
                out.setdefault(e.source, []).append((e, e.target))
            if args.direction in ("in", "both"):
                out.setdefault(e.target, []).append((e, e.source))
        lines = [_line(seed)]
        seen = {seed.id}

        def walk(at: str, level: int) -> None:
            for edge, other in sorted(out.get(at, []), key=lambda p: (p[0].kind, p[1])):
                node = by_id.get(other)
                if node is None:
                    continue
                arrow = "→" if edge.source == at else "←"
                repeat = other in seen
                lines.append(
                    f"{'  ' * level}{arrow} {edge.kind}{_mark(edge)} {node.qualified_name or node.name}  {_where(node)}{'  (shown above)' if repeat else '  id=' + node.id}"
                )
                if not repeat and level < args.depth:
                    seen.add(other)
                    walk(other, level + 1)

        walk(seed.id, 1)
        lines.append(MARKS)
        body, cut = _capped(lines, "Lower depth or pass edge_kinds.")
        return _result(
            f"{_origin(found)}\n{body}",
            f"{len(found.nodes) - 1} neighbours of {seed.name}",
            found,
            cut,
            found.nodes,
            found.edges,
        )


class KgPathArgs(AgentToolArgs):
    source: NODE_ID
    target: NODE_ID
    edge_kinds: list[KgEdgeKind] = Field(default_factory=list, max_length=14)


class KgPath(Tool):
    name = "kg_path"
    description = (
        "Find how one declaration reaches another: up to three shortest chains of calls (or the edge kinds you pass), each hop with "
        "file:line. Use it to answer 'how does A end up calling B' instead of reading each file. source and target are ids from "
        "kg_search. Search depth is 8 hops. Says 'no path' when none exists in the analysed code (dynamic calls and calls on library "
        "objects are not followed)."
    )
    args_model = KgPathArgs

    async def run(self, ctx: ToolContext, args: KgPathArgs) -> AgentToolResultV1:
        found = await _ask(
            ctx,
            KgPathQueryV1(
                source=args.source, target=args.target, edge_kinds=args.edge_kinds or ["calls"]
            ),
        )
        if isinstance(found, AgentToolResultV1):
            return found
        by_id = {n.id: n for n in found.nodes}
        lines: list[str] = []
        if not found.edges:
            lines.append("no path between them in the analysed code")
        else:
            # rebuild each chain from the source along the returned edges
            starts = [e for e in found.edges if e.source == args.source]
            for first in starts[:3]:
                chain = [first]
                while chain[-1].target != args.target and len(chain) < 9:
                    nxt = next((e for e in found.edges if e.source == chain[-1].target), None)
                    if nxt is None:
                        break
                    chain.append(nxt)
                head = by_id.get(args.source)
                row = [head.name if head else args.source]
                for e in chain:
                    n = by_id.get(e.target)
                    where = (
                        f"{e.evidence.path}:{e.evidence.range.start_line}"
                        if e.evidence.path and e.evidence.range
                        else ""
                    )
                    row.append(f"-{e.kind}{_mark(e)}@{where}-> {n.name if n else e.target}")
                lines.append(" ".join(row))
            lines.append(MARKS)
        body, cut = _capped(lines, "")
        return _result(
            f"{_origin(found)}\n{body}",
            f"{found.summary.get('paths', 0)} paths",
            found,
            cut,
            found.nodes,
            found.edges,
        )


class KgImpactArgs(AgentToolArgs):
    id: NODE_ID


class KgImpact(Tool):
    name = "kg_impact"
    description = (
        "Everything that depends on a declaration: its callers, their callers and importers up to 4 levels (500 nodes), grouped by "
        "file, with the tests that reach it. Use it BEFORE changing a function's signature or behaviour to know what to update and "
        "which tests to run, instead of grepping for its name. id from kg_search. Only edges the analysis resolved are followed."
    )
    args_model = KgImpactArgs

    async def run(self, ctx: ToolContext, args: KgImpactArgs) -> AgentToolResultV1:
        found = await _ask(ctx, KgImpactQueryV1(id=args.id))
        if isinstance(found, AgentToolResultV1):
            return found
        by_id = {n.id: n for n in found.nodes}
        lines = [
            _line(found.nodes[0]),
            f"affected: {found.summary.get('affected', 0)} declarations in {found.summary.get('files', 0)} files; tests reaching it: {found.summary.get('tests', 0)}",
        ]
        for group in found.groups:
            names = [by_id[i].name for i in group.ids if i in by_id]
            lines.append(
                f"  {group.key}: {', '.join(names[:12])}{' ...' if group.count > 12 else ''}"
            )
        tests = [n.name for n in found.nodes[1:] if n.properties.get("is_test")]
        if tests:
            lines.append("tests: " + ", ".join(tests[:15]))
        body, cut = _capped(lines, "")
        return _result(
            f"{_origin(found)}\n{body}",
            f"{found.summary.get('affected', 0)} affected",
            found,
            cut,
            found.nodes,
        )


class ArchOverviewArgs(AgentToolArgs):
    map_tokens: Annotated[int, Field(ge=0, le=4000)] = 0
    focus: Annotated[str, Field(max_length=200)] | None = None


class ArchOverview(Tool):
    name = "arch_overview"
    description = (
        "A one-screen picture of the repository: languages, the largest packages, the most connected declarations (hubs) and how "
        "much of the call graph is unresolved. Use it FIRST on an unfamiliar repository, before grep or read_file, to decide where "
        "to look. No arguments are needed. Set map_tokens (200 to 4000) to add a ranked map of the files that matter most with their "
        "main signatures, and focus to tilt it toward the files, symbols or words your task is about (for example 'checkout cart.py'). "
        "The unresolved rates say how far to trust the graph."
    )
    args_model = ArchOverviewArgs

    async def run(self, ctx: ToolContext, args: ArchOverviewArgs) -> AgentToolResultV1:
        found = await _ask(ctx, KgOverviewQueryV1())
        if isinstance(found, AgentToolResultV1):
            return found
        s = found.summary
        lines = [
            "languages: "
            + ", ".join(
                f"{g.key.split(':', 1)[1]} ({g.count})"
                for g in found.groups
                if g.key.startswith("language:")
            )
        ]
        lines.append(
            "packages: "
            + ", ".join(
                f"{g.key.split(':', 1)[1]} ({g.count})"
                for g in [g for g in found.groups if g.key.startswith("package:")][:12]
            )
        )
        lines.append(
            "nodes: " + ", ".join(f"{k[6:]} {v}" for k, v in s.items() if k.startswith("nodes_"))
        )
        lines.append(
            f"calls: {s.get('call_sites', 0)} sites; unresolved {s.get('call_sites_unresolved', 0)} (rate {s.get('call_unresolved_rate', 0)}), ambiguous {s.get('call_sites_ambiguous', 0)}, outside the repository {s.get('call_sites_external', 0)}"
        )
        lines.append(
            f"imports without a target: {s.get('import_sites_without_target', 0)} of {s.get('import_sites', 0)}"
        )
        lines.append(
            f"entrypoints: {s.get('entrypoints', 0)}; features: {s.get('features', 0)} (kg_feature lists them)"
        )
        if (
            s.get("session_files_refreshed")
            or s.get("session_files_stale")
            or s.get("session_files_removed")
        ):
            lines.append(
                f"this session's edits: {s.get('session_files_refreshed', 0)} files re-read, {s.get('session_files_removed', 0)} removed, {s.get('session_files_stale', 0)} stale (read stale ones with read_file)"
            )
        lines.append("hubs (most connected):")
        lines += [f"  {_line(n)}" for n in found.nodes]
        if args.map_tokens >= 200:
            words = (args.focus or "").split()
            asked = await _ask(
                ctx,
                KgRepoMapQueryV1(
                    budget_tokens=args.map_tokens,
                    focus_paths=[w for w in words if "/" in w or "." in w][:20],
                    focus_symbols=[w for w in words if "/" not in w and "." not in w][:20],
                    focus_text=args.focus,
                ),
            )
            if not isinstance(asked, AgentToolResultV1) and asked.rendered:
                lines.append(
                    f"repo map (about {asked.summary.get('tokens', 0)} tokens, {asked.summary.get('files_shown', 0)} of {asked.summary.get('files_total', 0)} files, most relied-on first{'; tilted to your focus' if asked.summary.get('personalised') else ''}):"
                )
                lines += [f"  {row}" for row in asked.rendered.splitlines()]
        body, cut = _capped(lines, "")
        return _result(f"{_origin(found)}\n{body}", "repository overview", found, cut, found.nodes)


class KgFeatureArgs(AgentToolArgs):
    id: Annotated[str, Field(min_length=1, max_length=2048)] | None = None
    entrypoints: bool = False


class KgFeature(Tool):
    name = "kg_feature"
    description = (
        "Understand the repository by what it does for people, not by files: with no id it lists the features (groups of routes, commands, "
        "jobs and pages with the code they reach) and their sizes; with a feature id it gives that feature's entrypoints, its code by file, "
        "the outside libraries it calls and the tests that reach it. Use it instead of browsing directories when asked 'how does X work "
        "end to end'. Set entrypoints=true to list every way in (routes, commands, consumers, schedules, pages) with its handler. Features "
        "are derived from names and call chains, so check a member before relying on it; capped at 300 members."
    )
    args_model = KgFeatureArgs

    async def run(self, ctx: ToolContext, args: KgFeatureArgs) -> AgentToolResultV1:
        if args.entrypoints:
            found = await _ask(ctx, KgEntrypointsQueryV1())
            if isinstance(found, AgentToolResultV1):
                return found
            lines = [f"{g.key}: {g.count}" for g in found.groups]
            handlers = {e.source: e.target for e in found.edges if e.kind == "enters"}
            by_id = {n.id: n for n in found.nodes}
            for n in [n for n in found.nodes if n.kind == "entrypoint"]:
                target = by_id.get(handlers.get(n.id, ""))
                lines.append(
                    f"{n.properties.get('entry_kind')} {n.name}  {_where(n)}  -> {target.qualified_name if target else '?'}  id={n.id}"
                )
            body, cut = _capped(lines or ["no entrypoints found"], "Ask for one feature instead.")
            return _result(
                f"{_origin(found)}\n{body}",
                f"{len(found.nodes)} entrypoint nodes",
                found,
                cut,
                found.nodes,
                found.edges,
            )
        found = await _ask(ctx, KgFeatureQueryV1(id=args.id))
        if isinstance(found, AgentToolResultV1):
            return found
        if args.id is None:
            lines = [
                f"{found.summary.get('features', 0)} features, {found.summary.get('entrypoints', 0)} entrypoints"
            ]
            by_id = {n.id: n for n in found.nodes}
            for g in found.groups:
                node = by_id.get(g.ids[0]) if g.ids else None
                note = (
                    " (shared infrastructure)"
                    if node is not None and node.properties.get("platform")
                    else ""
                )
                lines.append(
                    f"  {g.key}: {g.count} declarations{note}  id={g.ids[0] if g.ids else ''}"
                )
            body, cut = _capped(lines, "Ask for a feature by id.")
            return _result(
                f"{_origin(found)}\n{body}",
                f"{len(found.groups)} features",
                found,
                cut,
                found.nodes,
            )
        s = found.summary
        lines = [
            _line(found.nodes[0]),
            f"members: {s.get('members', 0)}; entrypoints: {s.get('entrypoints', 0)}; outside dependencies: {s.get('external_dependencies', 0)}; tests reaching it: {s.get('tests', 0)}",
        ]
        entry = [n for n in found.nodes[1:] if n.kind == "entrypoint"]
        lines += [f"entrypoint {n.name}  {_where(n)}" for n in entry]
        by_id = {n.id: n for n in found.nodes}
        for g in found.groups:
            if g.key.startswith("file:"):
                names = [by_id[i].name for i in g.ids if i in by_id]
                lines.append(
                    f"  {g.key[5:]}: {', '.join(names[:12])}{' ...' if g.count > 12 else ''}"
                )
            elif g.key.startswith("external:"):
                lines.append(f"  calls outside: {g.key[9:]} ({g.count})")
            elif g.key == "tests" and g.count:
                lines.append(
                    "  tests: "
                    + ", ".join(by_id[i].name if i in by_id else i[:40] for i in g.ids[:10])
                )
        body, cut = _capped(lines, "")
        return _result(
            f"{_origin(found)}\n{body}", f"feature {found.nodes[0].name}", found, cut, found.nodes
        )


class EvidenceGetArgs(AgentToolArgs):
    id: Annotated[str, Field(min_length=3, max_length=200)]


class EvidenceGet(Tool):
    name = "evidence_get"
    description = (
        "Look up the evidence behind a graph fact: which analysis produced it, its basis (observed, derived or inferred), how complete "
        "it was and its limits, and the source range. id is an ev-<uuid> id from a result, or a source range written path:start-end. "
        "Use it to check how much to trust an edge before you cite it. Ids that name only a source range answer with that range."
    )
    args_model = EvidenceGetArgs

    async def run(self, ctx: ToolContext, args: EvidenceGetArgs) -> AgentToolResultV1:
        if ctx.graph is None:
            return fail(
                "unavailable", "no_graph", "The knowledge graph is not available for this session."
            )
        found = re.fullmatch(r"ev-([0-9a-fA-F-]{36})", args.id)
        if found:
            try:
                view = await ctx.graph.evidence(UUID(found.group(1)))
            except ValueError:
                view = None
            if view is None:
                return fail("invalid", "unknown_evidence", "No stored evidence has that id.")
            where = (
                f"{view.path}:{view.start_line}-{view.end_line}"
                if view.path and view.start_line
                else "(no source range)"
            )
            lines = [
                f"provider: {view.provider}",
                f"operation: {view.operation}",
                f"basis: {view.basis}",
                f"coverage: {view.coverage}",
                f"range: {where}",
            ]
            lines += [f"limitation: {x}" for x in view.limitations[:10]]
            ev = EvidenceRef(
                evidence_id=args.id,
                provenance=SourceRangeProvenance(
                    path=view.path,
                    start_line=view.start_line,
                    end_line=view.end_line or view.start_line,
                )
                if view.path and view.start_line
                else None,
            )
            return succeed(
                "\n".join(lines), summary=f"evidence {view.basis}, {view.coverage}", evidence=[ev]
            )
        span = re.fullmatch(r"(.+):(\d+)-(\d+)", args.id)
        if span and not is_sensitive(span.group(1)):
            path, start, end = span.group(1), int(span.group(2)), int(span.group(3))
            if 1 <= start <= end:
                ev = EvidenceRef(
                    evidence_id=evidence_id("kg", path, start, end),
                    provenance=SourceRangeProvenance(path=path, start_line=start, end_line=end),
                )
                return succeed(
                    f"source range {path} lines {start}-{end} (static analysis; read it with read_file)",
                    summary="a source range",
                    evidence=[ev],
                )
        return fail(
            "invalid",
            "bad_evidence_id",
            "Pass an ev-<uuid> id from a graph result, or a source range as path:start-end.",
        )


def graph_tools() -> list[Tool]:
    return [
        KgSearch(),
        KgSymbol(),
        KgNeighbors(),
        KgPath(),
        KgImpact(),
        KgFeature(),
        ArchOverview(),
        EvidenceGet(),
    ]
