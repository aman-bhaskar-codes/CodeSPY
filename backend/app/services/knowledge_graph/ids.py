# ruff: noqa: E501
"""Stable ids for graph elements: ``prefix:part@part``, parts percent-encoded (any text round-trips)."""

from urllib.parse import quote, unquote

PREFIXES = frozenset(
    {"mod", "sym", "file", "pkg", "ext", "route", "model", "cfg", "test", "entry", "feat", "repo"}
)
_SAFE = "/._-"  # readable in the common case; everything else, '@' and ':' included, is encoded
MAX_ID = 4096


class GraphIdError(ValueError):
    pass


def encode(prefix: str, *parts: str) -> str:
    if prefix not in PREFIXES or not parts:
        raise GraphIdError("unknown id prefix or no parts")
    out = f"{prefix}:" + "@".join(quote(p, safe=_SAFE) for p in parts)
    if len(out) > MAX_ID:
        raise GraphIdError("id too long")
    return out


def decode(value: str) -> tuple[str, tuple[str, ...]]:
    prefix, sep, rest = value.partition(":")
    if not sep or prefix not in PREFIXES or not rest or len(value) > MAX_ID:
        raise GraphIdError("not a graph id")
    return prefix, tuple(unquote(p) for p in rest.split("@"))


def module_id(path: str) -> str:
    return encode("mod", path)


def symbol_id(qualified_name: str, path: str) -> str:
    return encode("sym", qualified_name, path)
