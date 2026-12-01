# ruff: noqa: E501
"""A person's workbench settings and keybindings, kept on the server so they follow them across browsers (VSC-10).

Both are JSON with comments, as VS Code writes them. The server stores the text exactly as saved (so comments and
ordering survive) after checking it: bounded size and depth, the right overall shape, plain key names, and no key that
looks like it holds a secret. Settings are one object; keybindings are an array of objects.
"""

import re
from typing import Annotated, Any, Literal

from pydantic import Field

from app.domain.scope import Contract

PreferenceKind = Literal["settings", "keybindings"]
MAX_PREFERENCE_BYTES = 64 * 1024
MAX_ENTRIES = 500
MAX_DEPTH = 6
_KEY = re.compile(r"^[A-Za-z0-9_.:\-\[\]@/ ]{1,200}$")
_SECRET = re.compile(r"(secret|password|passwd|token|api[_-]?key|credential|private[_-]?key)", re.I)


class PreferenceV1(Contract):
    kind: PreferenceKind
    content: str
    revision: int = Field(ge=0)


class PreferencePutV1(Contract):
    content: Annotated[str, Field(max_length=MAX_PREFERENCE_BYTES)]
    #: The revision the editor loaded (0 when nothing was stored yet); a different current revision is a conflict.
    base_revision: int = Field(ge=0)


class PreferenceRefused(ValueError):  # noqa: N818
    """The content is not acceptable; the message is a fixed, safe reason."""


def strip_jsonc(text: str) -> str:
    """Remove ``//`` and ``/* */`` comments (outside strings) and trailing commas, so ``json`` can read it."""
    out: list[str] = []
    i, n = 0, len(text)
    in_string = False
    while i < n:
        c = text[i]
        if in_string:
            out.append(c)
            if c == "\\" and i + 1 < n:
                out.append(text[i + 1])
                i += 2
                continue
            if c == '"':
                in_string = False
            i += 1
        elif c == '"':
            in_string = True
            out.append(c)
            i += 1
        elif text.startswith("//", i):
            while i < n and text[i] != "\n":
                i += 1
        elif text.startswith("/*", i):
            end = text.find("*/", i + 2)
            if end == -1:
                raise PreferenceRefused("unterminated comment")
            i = end + 2
        else:
            out.append(c)
            i += 1
    return re.sub(r",(\s*[\]}])", r"\1", "".join(out))


def _walk(value: Any, depth: int, count: list[int]) -> None:
    if depth > MAX_DEPTH:
        raise PreferenceRefused("nested too deeply")
    count[0] += 1
    if count[0] > MAX_ENTRIES * 20:
        raise PreferenceRefused("too large")
    if isinstance(value, dict):
        for key, item in value.items():
            if not _KEY.fullmatch(key) or _SECRET.search(key):
                raise PreferenceRefused("a setting name is not allowed")
            _walk(item, depth + 1, count)
    elif isinstance(value, list):
        for item in value:
            _walk(item, depth + 1, count)
    elif isinstance(value, str) and len(value) > 4096:
        raise PreferenceRefused("a value is too long")


def validate_preference(kind: PreferenceKind, content: str) -> None:
    import json

    if "\x00" in content or len(content.encode("utf-8")) > MAX_PREFERENCE_BYTES:
        raise PreferenceRefused("too large or not text")
    try:
        value = json.loads(strip_jsonc(content) or ("{}" if kind == "settings" else "[]"))
    except (ValueError, RecursionError):
        raise PreferenceRefused("not valid JSON with comments") from None
    if kind == "settings":
        if not isinstance(value, dict):
            raise PreferenceRefused("settings are one object")
        if len(value) > MAX_ENTRIES:
            raise PreferenceRefused("too many settings")
    else:
        if not isinstance(value, list) or not all(isinstance(v, dict) for v in value):
            raise PreferenceRefused("keybindings are a list of objects")
        if len(value) > MAX_ENTRIES:
            raise PreferenceRefused("too many keybindings")
    _walk(value, 0, [0])
