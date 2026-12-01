# ruff: noqa: E501
"""Resolve call sites to the declarations they may reach, from per-file facts alone (ADR 0013).

Each call is resolved by the best rule that applies, and the answer says how it was reached:

1. a name defined in the same file, or in the same package (directory), for a call with no receiver;
2. a name the file imports (a binding, an alias or a named import), looked up in the imported files or package;
3. a receiver that names an imported module or package (``fmt.Println``, ``util::tick``, ``db.find``);
4. a receiver that names a type declared in the repository (``Config::load``, ``Util.log``);
5. otherwise the name alone: one method of that name in the repository is ``resolved`` (basis ``inferred``),
   two to five are ``ambiguous``, more are ``unresolved``;
6. a call into something the repository does not contain is ``external``; a Go builtin is ``external`` too.

Dynamic dispatch, reflection and receiver types are not modelled: they appear as rule 5 guesses or as
``unresolved`` with a reason. Nothing here executes or loads the code it reads.
"""

import re
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from posixpath import dirname, splitext
from typing import Literal

from app.analyzers.graph.build import FileEntry, ImportOutcomes
from app.analyzers.graph.index import FILE, PACKAGE
from app.analyzers.graph.resolvers import Outcome
from app.contracts.ast_facts import CallSiteFactV1, ImportFactV1, SymbolFactV1
from app.domain.source_ranges import SourceRangeV1

MAX_TARGETS = 5  # a name with more candidates than this is too common to point at anything
CALLABLE = frozenset({"function", "method"})
TYPES = frozenset({"class", "struct", "interface", "enum", "trait", "type_alias"})
GO_BUILTINS = frozenset(
    [
        "append",
        "cap",
        "clear",
        "close",
        "complex",
        "copy",
        "delete",
        "imag",
        "len",
        "make",
        "max",
        "min",
        "new",
        "panic",
        "print",
        "println",
        "real",
        "recover",
    ]
)
_VERSION = re.compile(r"^v\d+$")


@dataclass(frozen=True)
class Target:
    path: str
    qualified_name: str
    kind: str


@dataclass(frozen=True)
class ResolvedCall:
    path: str
    caller: str | None
    callee: str
    receiver: str | None
    kind: str
    range: SourceRangeV1
    resolution: Literal["resolved", "ambiguous", "external", "unresolved"]
    basis: Literal["derived", "inferred"]
    targets: tuple[Target, ...] = ()
    external: str | None = None
    reason: str | None = None


def _go_package_name(module: str) -> str:
    segments = [s for s in module.split("/") if s]
    if len(segments) > 1 and _VERSION.match(segments[-1]):
        segments = segments[:-1]
    return segments[-1] if segments else module


def _binding_keys(language: str, imp: ImportFactV1) -> list[str]:
    """The names this import makes usable in the file."""
    keys: list[str] = []
    if imp.alias:
        keys.append(imp.alias)
    for name in imp.names:
        keys.append(name.alias or name.name)
    if keys:
        return keys
    module = imp.module
    if language == "go":
        return [_go_package_name(module)]
    if language == "java":
        return [module.rsplit(".", 1)[-1]]
    if language == "rust":
        return [module.rsplit("::", 1)[-1]]
    if language in {"javascript", "jsx", "typescript", "tsx"}:
        base = splitext(module.rstrip("/").rsplit("/", 1)[-1])[0]
        return [base] if base and base not in {".", ".."} else []
    return []


class _Lookup:
    def __init__(self, files: Sequence[FileEntry], imports: ImportOutcomes) -> None:
        self.imports = imports
        self.entries = {f.path: f for f in files}
        self.by_file: dict[str, list[SymbolFactV1]] = {f.path: list(f.facts.symbols) for f in files}
        self.by_dir: dict[str, list[str]] = defaultdict(
            list
        )  # directory -> its analyzed files, sorted
        for path in sorted(self.entries):
            self.by_dir[dirname(path)].append(path)
        self.callables_by_name: dict[str, list[tuple[str, SymbolFactV1]]] = defaultdict(list)
        self.types_by_name: dict[str, list[tuple[str, SymbolFactV1]]] = defaultdict(list)
        for f in files:
            for s in f.facts.symbols:
                if s.kind in CALLABLE:
                    self.callables_by_name[s.name].append((f.path, s))
                elif s.kind in TYPES:
                    self.types_by_name[s.name].append((f.path, s))

    def files_of(self, target: str) -> list[str]:
        """The analyzed files a graph node id stands for: one file, or every file of a package directory."""
        if target.startswith(FILE):
            path = target[len(FILE) :]
            return [path] if path in self.entries else []
        if target.startswith(PACKAGE):
            directory = target[len(PACKAGE) :]
            directory = "" if directory == "." else directory
            return list(self.by_dir.get(directory, []))
        return []

    def named_in(self, paths: Sequence[str], name: str, kinds: frozenset[str]) -> list[Target]:
        found: list[Target] = []
        for path in paths:
            for s in self.by_file.get(path, []):
                if s.name == name and s.kind in kinds:
                    found.append(Target(path, s.qualified_name, s.kind))
        return found

    def same_package(self, path: str) -> list[str]:
        return list(self.by_dir.get(dirname(path), []))


def _decide(
    call: CallSiteFactV1,
    path: str,
    targets: list[Target],
    basis: Literal["derived", "inferred"],
    reason_if_none: str,
) -> ResolvedCall:
    unique = list(dict.fromkeys(targets))
    if not unique:
        return ResolvedCall(
            path, call.caller, call.callee, call.receiver, call.kind, call.range,
            "unresolved", basis, reason=reason_if_none,
        )  # fmt: skip
    if len(unique) == 1:
        return ResolvedCall(
            path, call.caller, call.callee, call.receiver, call.kind, call.range,
            "resolved", basis, tuple(unique),
        )  # fmt: skip
    if len(unique) <= MAX_TARGETS:
        return ResolvedCall(
            path, call.caller, call.callee, call.receiver, call.kind, call.range,
            "ambiguous", "inferred", tuple(unique),
        )  # fmt: skip
    return ResolvedCall(
        path, call.caller, call.callee, call.receiver, call.kind, call.range,
        "unresolved", "inferred", reason="too_many_candidates",
    )  # fmt: skip


def resolve_calls(files: Sequence[FileEntry], imports: ImportOutcomes) -> list[ResolvedCall]:
    """Resolve every call site of every analyzed file."""
    look = _Lookup(files, imports)
    resolved: list[ResolvedCall] = []
    for entry in sorted(files, key=lambda f: f.path):
        if not entry.facts.calls:
            continue
        language = entry.language
        # binding name -> (import position, outcomes)
        bindings: dict[str, list[tuple[ImportFactV1, tuple[Outcome, ...]]]] = defaultdict(list)
        for position, imp in enumerate(entry.facts.imports):
            outcomes = imports.by_import.get((entry.path, position), ())
            for key in _binding_keys(language, imp):
                bindings[key].append((imp, outcomes))
        for call in entry.facts.calls:
            resolved.append(_resolve_one(look, entry, bindings, call))
    return resolved


def _through_binding(
    look: _Lookup,
    entry: FileEntry,
    call: CallSiteFactV1,
    uses: list[tuple[ImportFactV1, tuple[Outcome, ...]]],
    name_in_target: str,
    kinds: frozenset[str],
) -> ResolvedCall | None:
    """Resolve ``name_in_target`` through the imports that bind the name the call used."""
    targets: list[Target] = []
    external: str | None = None
    unresolved = False
    for imp, outcomes in uses:
        for outcome in outcomes:
            if outcome.resolution == "external":
                external = outcome.external or imp.module
            elif outcome.resolution in {"resolved", "ambiguous"}:
                paths = [p for t in outcome.targets for p in look.files_of(t)]
                targets += look.named_in(paths, name_in_target, kinds)
            else:
                unresolved = True
    if targets:
        return _decide(call, entry.path, targets, "derived", "not_found")
    if external is not None:
        return ResolvedCall(
            entry.path, call.caller, call.callee, call.receiver, call.kind, call.range,
            "external", "derived", external=external,
        )  # fmt: skip
    if unresolved:
        return _decide(call, entry.path, [], "derived", "import_unresolved")
    return None


def _resolve_one(
    look: _Lookup,
    entry: FileEntry,
    bindings: dict[str, list[tuple[ImportFactV1, tuple[Outcome, ...]]]],
    call: CallSiteFactV1,
) -> ResolvedCall:
    path, language = entry.path, entry.language
    kinds = TYPES if call.kind == "new" else CALLABLE
    receiver = call.receiver
    if receiver is None:
        local = look.named_in([path], call.callee, kinds)
        if local:
            return _decide(call, path, local, "derived", "not_found")
        package = look.named_in(look.same_package(path), call.callee, kinds)
        if package:
            return _decide(call, path, package, "derived", "not_found")
        if call.callee in bindings:
            # a named import: the binding may be an alias of a differently named export
            via = _through_binding(
                look,
                entry,
                call,
                bindings[call.callee],
                _imported_name(bindings[call.callee], call.callee),
                kinds,
            )
            if via is not None:
                return via
        if language == "go" and call.callee in GO_BUILTINS:
            return ResolvedCall(
                path, call.caller, call.callee, None, call.kind, call.range,
                "external", "derived", external="builtin",
            )  # fmt: skip
        pool = look.types_by_name if call.kind == "new" else look.callables_by_name
        guessed = [Target(p, s.qualified_name, s.kind) for p, s in pool.get(call.callee, [])]
        return _decide(call, path, guessed, "inferred", "not_found")
    segments = [seg for seg in re.split(r"::|\.", receiver) if seg]
    head = segments[0] if segments else receiver
    # a binding named by the first or the last segment: `fmt.Println`, `crate::util::tick`, `this.db.find`
    for name in dict.fromkeys([head, segments[-1] if segments else head]):
        if name in bindings:
            via = _through_binding(look, entry, call, bindings[name], call.callee, kinds | CALLABLE)
            if via is not None:
                return via
    own_types = [
        Target(p, s.qualified_name, s.kind)
        for p, s in look.callables_by_name.get(call.callee, [])
        if s.container and s.container.rsplit(".", 1)[-1] == head
    ]
    if own_types:
        return _decide(call, path, own_types, "derived", "not_found")
    # a receiver we cannot place (a variable, `self`, a field): the method name alone
    pool_calls = look.types_by_name if call.kind == "new" else look.callables_by_name
    named = [Target(p, s.qualified_name, s.kind) for p, s in pool_calls.get(call.callee, [])]
    same_file = [t for t in named if t.path == path]
    if len(same_file) == 1:
        return _decide(call, path, same_file, "inferred", "not_found")
    return _decide(call, path, named, "inferred", "not_found")


def _imported_name(uses: list[tuple[ImportFactV1, tuple[Outcome, ...]]], binding: str) -> str:
    """The exported name behind a binding: ``b`` for ``import {a as b}``, or the binding itself."""
    for imp, _ in uses:
        for name in imp.names:
            if (name.alias or name.name) == binding:
                return name.name
    return binding
