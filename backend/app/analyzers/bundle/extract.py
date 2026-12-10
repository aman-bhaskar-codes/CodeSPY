"""Reads a JavaScript bundle as bytes and reports what it shows, never running it.

Regex over bytes keeps every fact a byte region. All patterns are linear and every list is
capped, so a hostile bundle cannot make this slow or large. A bundle that matches nothing gets
bundler ``unknown`` and empty lists, which means "not seen", not "absent".
"""

import base64
import hashlib
import json
import re
from typing import Any
from uuid import UUID

from app.contracts.binary_facts import ByteRegionV1
from app.contracts.bundle_facts import (
    MAX_HOSTS,
    MAX_SOURCES,
    BundleFactsV1,
    BundleHostV1,
    Bundler,
    Capability,
    CapabilityHintV1,
    SourceMapV1,
)

MAX_MAP_BYTES = 8 * 1024 * 1024
_MAP_RE = re.compile(rb"//[#@]\s*sourceMappingURL=([^\s'\"]+)")
_INLINE = b"data:application/json"
_HOST_RE = re.compile(rb"https?://([A-Za-z0-9][A-Za-z0-9.-]{0,252})")

#: Order matters: the first signature that matches names the bundler.
_BUNDLERS: tuple[tuple[Bundler, re.Pattern[bytes]], ...] = (
    ("webpack", re.compile(rb"__webpack_require__|webpackChunk|webpackJsonp")),
    ("parcel", re.compile(rb"parcelRequire")),
    ("vite", re.compile(rb"__vitePreload|__vite__|import\.meta\.hot")),
    ("browserify", re.compile(rb"\(function\(\)\{function \w,\w,\w\)\{function \w\(")),
    ("esbuild", re.compile(rb"__commonJS|__toESM|__esm\(")),
    ("rollup", re.compile(rb"Object\.defineProperty\(exports,\s*'__esModule'|//\s*rollup")),
)
_CAPABILITIES: tuple[tuple[Capability, re.Pattern[bytes]], ...] = (
    ("dynamic_eval", re.compile(rb"\beval\s*\(|new\s+Function\s*\(")),
    ("network_fetch", re.compile(rb"\bfetch\s*\(|XMLHttpRequest")),
    ("websocket", re.compile(rb"new\s+WebSocket\s*\(")),
    ("browser_storage", re.compile(rb"localStorage|sessionStorage|indexedDB")),
    ("electron_ipc", re.compile(rb"ipcRenderer|ipcMain|contextBridge")),
    ("node_process", re.compile(rb"child_process|require\(['\"]fs['\"]\)")),
    ("crypto", re.compile(rb"crypto\.subtle|createCipheriv|createHash\(")),
    ("webassembly", re.compile(rb"WebAssembly\.")),
)


def _region(start: int, length: int) -> ByteRegionV1:
    return ByteRegionV1(file_offset=start, length=length)


def _bundler(data: bytes) -> tuple[Bundler, ByteRegionV1 | None]:
    for name, pattern in _BUNDLERS:
        m = pattern.search(data)
        if m:
            return name, _region(m.start(), m.end() - m.start())
    return "unknown", None


def _source_map(data: bytes) -> SourceMapV1:
    matches = list(_MAP_RE.finditer(data))
    found = matches[-1] if matches else None  # the last reference wins, as in browsers
    if found is None:
        return SourceMapV1(kind="none")
    region = _region(found.start(), found.end() - found.start())
    ref = found.group(1)
    if not ref.startswith(_INLINE):
        return SourceMapV1(
            kind="external",
            reference=ref[:256].decode("utf-8", "replace"),
            region=region,
        )
    return _inline_map(ref, region)


def _inline_map(ref: bytes, region: ByteRegionV1) -> SourceMapV1:
    marker = ref.find(b"base64,")
    inline = SourceMapV1(kind="inline", reference="data:application/json;base64", region=region)
    if marker < 0 or len(ref) > MAX_MAP_BYTES * 4 // 3 + 64:
        return inline
    try:
        parsed: Any = json.loads(base64.b64decode(ref[marker + 7 :], validate=True))
    except ValueError:
        return inline
    if not isinstance(parsed, dict):
        return inline
    sources = parsed.get("sources")
    names = (
        [s[:512] for s in sources if isinstance(s, str)][:MAX_SOURCES]
        if isinstance(sources, list)
        else []
    )
    version = parsed.get("version")
    return inline.model_copy(
        update={
            "version": version if isinstance(version, int) and 0 <= version <= 100 else None,
            "sources": tuple(names),
            "has_sources_content": isinstance(parsed.get("sourcesContent"), list),
        }
    )


def _capabilities(data: bytes) -> tuple[CapabilityHintV1, ...]:
    out = []
    for name, pattern in _CAPABILITIES:
        hits = list(pattern.finditer(data))
        if hits:
            first = hits[0]
            out.append(
                CapabilityHintV1(
                    name=name,
                    count=len(hits),
                    region=_region(first.start(), first.end() - first.start()),
                )
            )
    return tuple(out)


def _hosts(data: bytes) -> tuple[tuple[BundleHostV1, ...], bool]:
    seen: dict[str, tuple[int, int, int]] = {}
    for m in _HOST_RE.finditer(data):
        host = m.group(1).decode("ascii").lower().rstrip(".")
        if not host:
            continue
        count, start, length = seen.get(host, (0, m.start(1), len(m.group(1))))
        seen[host] = (count + 1, start, length)
    ordered = sorted(seen.items())
    return (
        tuple(
            BundleHostV1(host=h, count=c, region=_region(s, n))
            for h, (c, s, n) in ordered[:MAX_HOSTS]
        ),
        len(ordered) > MAX_HOSTS,
    )


def extract_bundle_facts(file_id: UUID, path: str, data: bytes) -> BundleFactsV1:
    lines = data.count(b"\n") + (1 if data and not data.endswith(b"\n") else 0)
    bundler, bundler_region = _bundler(data)
    hosts, truncated = _hosts(data)
    return BundleFactsV1(
        file_id=file_id,
        path=path,
        sha256=hashlib.sha256(data).hexdigest(),
        size=len(data),
        line_count=lines,
        minified=bool(data) and len(data) / max(lines, 1) > 300,
        bundler=bundler,
        bundler_region=bundler_region,
        source_map=_source_map(data),
        capabilities=_capabilities(data),
        hosts=hosts,
        truncated=truncated,
    )
