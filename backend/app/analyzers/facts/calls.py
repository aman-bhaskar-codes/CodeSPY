"""Call sites from the syntax tree (Go, Java, Rust, JavaScript), resolved later from facts.

One walk finds every call expression. Each language says which nodes are calls and where the callee,
receiver and arguments are; the caller is the innermost function or method symbol holding the call.
"""

from bisect import bisect_right
from collections.abc import Callable, Sequence

from app.analyzers.facts.common import clip, text
from app.contracts.ast_facts import MAX_FILE_CALLS, CallSiteFactV1, SymbolFactV1
from app.domain.source_ranges import SourceRangeV1
from tree_sitter import Node

#: (callee, receiver, kind) read from a call node; None when it is not a call worth recording.
Reader = Callable[[bytes, Node], tuple[str, str | None, str] | None]


def _argument_count(node: Node) -> int:
    args = node.child_by_field_name("arguments")
    return len(args.named_children) if args is not None else 0


def _last(value: str, separators: Sequence[str]) -> tuple[str, str | None]:
    """Split ``a.b.c`` into (``c``, ``a.b``) at the rightmost separator that occurs."""
    best = max(((value.rfind(sep), sep) for sep in separators), key=lambda pair: pair[0])
    cut, sep = best
    if cut < 0:
        return value, None
    return value[cut + len(sep) :], value[:cut]


def go(data: bytes, node: Node) -> tuple[str, str | None, str] | None:
    if node.type != "call_expression":
        return None
    function = node.child_by_field_name("function")
    if function is None:
        return None
    if function.type == "identifier":
        return text(data, function), None, "call"
    if function.type == "selector_expression":
        field = function.child_by_field_name("field")
        operand = function.child_by_field_name("operand")
        if field is not None:
            return text(data, field), text(data, operand) or None, "call"
    return None  # a call on a computed value (a function literal, an index): not nameable


def java(data: bytes, node: Node) -> tuple[str, str | None, str] | None:
    if node.type == "method_invocation":
        name = node.child_by_field_name("name")
        obj = node.child_by_field_name("object")
        return (text(data, name), text(data, obj) or None, "call") if name is not None else None
    if node.type == "object_creation_expression":
        type_node = node.child_by_field_name("type")
        if type_node is None:
            return None
        written = text(data, type_node).split("<", 1)[0]
        callee, receiver = _last(written, (".",))
        return callee, receiver, "new"
    return None


def rust(data: bytes, node: Node) -> tuple[str, str | None, str] | None:
    if node.type != "call_expression":
        return None
    function = node.child_by_field_name("function")
    if function is None:
        return None
    if function.type == "identifier":
        return text(data, function), None, "call"
    if function.type == "scoped_identifier":
        callee, receiver = _last(text(data, function), ("::",))
        return callee, receiver, "call"
    if function.type == "field_expression":
        field = function.child_by_field_name("field")
        value = function.child_by_field_name("value")
        if field is not None:
            return text(data, field), text(data, value) or None, "call"
    if function.type == "generic_function":
        inner = function.child_by_field_name("function")
        if inner is not None:
            callee, receiver = _last(text(data, inner), ("::", "."))
            return callee, receiver, "call"
    return None


def javascript(data: bytes, node: Node) -> tuple[str, str | None, str] | None:
    if node.type == "call_expression":
        function = node.child_by_field_name("function")
        if function is None:
            return None
        if function.type == "identifier":
            return text(data, function), None, "call"
        if function.type == "member_expression":
            prop = function.child_by_field_name("property")
            obj = function.child_by_field_name("object")
            if prop is not None:
                return text(data, prop), text(data, obj) or None, "call"
        return None
    if node.type == "new_expression":
        constructor = node.child_by_field_name("constructor")
        if constructor is None:
            return None
        callee, receiver = _last(text(data, constructor), (".",))
        return callee, receiver, "new"
    return None


READERS: dict[str, Reader] = {
    "go": go,
    "java": java,
    "rust": rust,
    "javascript": javascript,
    "jsx": javascript,
    "typescript": javascript,
    "tsx": javascript,
}
CALLERS = frozenset({"function", "method"})


def _enclosing_index(symbols: Sequence[SymbolFactV1]) -> tuple[list[int], list[SymbolFactV1]]:
    """Function and method symbols ordered by where they start, for innermost-container lookup."""
    callers = sorted(
        (s for s in symbols if s.kind in CALLERS),
        key=lambda s: (s.range.start_byte, -s.range.end_byte),
    )
    return [s.range.start_byte for s in callers], callers


def _caller_of(starts: list[int], callers: list[SymbolFactV1], at: int) -> str | None:
    """The innermost function or method whose range holds ``at`` (the smallest containing range)."""
    best: SymbolFactV1 | None = None
    for i in range(bisect_right(starts, at) - 1, -1, -1):
        candidate = callers[i]
        if candidate.range.start_byte <= at < candidate.range.end_byte and (
            best is None
            or candidate.range.end_byte - candidate.range.start_byte
            < best.range.end_byte - best.range.start_byte
        ):
            best = candidate
    return best.qualified_name if best is not None else None


def extract_calls(
    language: str,
    data: bytes,
    root: Node,
    symbols: Sequence[SymbolFactV1],
    span: Callable[[Node], SourceRangeV1],
) -> tuple[tuple[CallSiteFactV1, ...], bool]:
    """Every call site (up to the per-file cap) with its caller; True when the cap cut some."""
    reader = READERS.get(language)
    if reader is None:
        return (), False
    starts, callers = _enclosing_index(symbols)
    found: list[CallSiteFactV1] = []
    stack = [root]
    truncated = False
    while stack:
        node = stack.pop()
        read = reader(data, node)
        if read is not None:
            callee, receiver, kind = read
            if callee:
                if len(found) >= MAX_FILE_CALLS:
                    truncated = True
                    stack.clear()
                    break
                found.append(
                    CallSiteFactV1(
                        kind="new" if kind == "new" else "call",
                        caller=_caller_of(starts, callers, node.start_byte),
                        callee=clip(callee, 512),
                        receiver=clip(receiver, 512) if receiver else None,
                        arguments=min(_argument_count(node), 1024),
                        range=span(node),
                    )
                )
        stack.extend(reversed(node.children))
    found.sort(key=lambda c: (c.range.start_byte, c.callee))
    return tuple(found), truncated
