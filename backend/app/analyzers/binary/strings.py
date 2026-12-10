"""Strings found in a binary: bounded, redacted before storage, hashed raw (ADR 0017)."""

import hashlib
import re
from collections.abc import Callable

from app.contracts.binary_facts import MAX_STRING_CHARS, BinaryStringV1, ByteRegionV1
from app.services.privacy_transform import SECRET_PATTERNS

#: Index of the section whose file bytes contain (offset, length), else None.
SectionLookup = Callable[[int, int], int | None]
MIN_LENGTH = 6
MAX_STRINGS = 5000
_ASCII = re.compile(rb"[\x20-\x7e]{%d,}" % MIN_LENGTH)
_UTF16LE = re.compile(rb"(?:[\x20-\x7e]\x00){%d,}" % MIN_LENGTH)


def redact(text: str) -> tuple[str, bool]:
    """Replace recognised secrets with ``[REDACTED:kind]``; report whether anything was replaced."""
    spans: list[tuple[int, int, str]] = []
    for kind, pattern in SECRET_PATTERNS:
        for match in pattern.finditer(text):
            start, end = match.span(1) if match.lastindex and match.group(1) else match.span()
            if start < end:
                spans.append((start, end, kind))
    if not spans:
        return text, False
    spans.sort(key=lambda s: (s[0], -(s[1] - s[0])))
    out: list[str] = []
    cursor = 0
    for start, end, kind in spans:
        if start < cursor:
            continue
        out.append(text[cursor:start])
        out.append(f"[REDACTED:{kind}]")
        cursor = end
    out.append(text[cursor:])
    return "".join(out), True


def extract_strings(
    data: bytes, section_of: SectionLookup, limit: int = MAX_STRINGS
) -> tuple[list[BinaryStringV1], bool]:
    """ASCII and UTF-16LE strings in file order. The flag says the cap cut the list short."""
    found: list[tuple[int, int, str, bytes]] = []
    for encoding, pattern in (("ascii", _ASCII), ("utf16le", _UTF16LE)):
        for match in pattern.finditer(data):
            found.append((match.start(), match.end(), encoding, match.group()))
    found.sort(key=lambda item: (item[0], item[2]))
    out: list[BinaryStringV1] = []
    for start, end, encoding, raw in found:
        if len(out) >= limit:
            return out, True
        text = raw.decode("ascii") if encoding == "ascii" else raw.decode("utf-16-le")
        shown, redacted = redact(text)
        truncated = len(shown) > MAX_STRING_CHARS
        out.append(
            BinaryStringV1(
                encoding=encoding,  # type: ignore[arg-type]
                text=shown[:MAX_STRING_CHARS],
                sha256=hashlib.sha256(raw).hexdigest(),
                redacted=redacted,
                truncated=truncated,
                region=ByteRegionV1(
                    file_offset=start, length=end - start, section=section_of(start, end - start)
                ),
            )
        )
    return out, False
