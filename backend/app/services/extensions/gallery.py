# ruff: noqa: E501
"""The CodeSPY extension gallery (curated tier): answers the VS Code Marketplace protocol for the allowlisted extensions only.

The browser and the dev container never talk to Open VSX. They talk to this proxy, which

* lists only extensions on the curated list (anything else is not found: there is no search over the whole registry),
* fetches a package once from the upstream registry, checks it (a zip whose own manifest names the extension that was asked
  for, at most ``MAX_VSIX_BYTES``, and the pinned SHA-256 when the list has one) and keeps it by SHA-256, so installs do not depend
  on the upstream being up and the bytes that were checked are the bytes that are served.

Signatures: only Microsoft's marketplace signs extensions, so the server runs with signature verification off
(``docs/acceptance/extension-gallery.md``); the pin and the curated list are the trust anchor instead.
"""

import hashlib
import io
import json
import re
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

MAX_VSIX_BYTES = 64 * 1024 * 1024
MAX_ENTRY_BYTES = 8 * 1024 * 1024
PAGE_SIZE_LIMIT = 100

ASSET_VSIX = "Microsoft.VisualStudio.Services.VSIXPackage"
ASSET_MANIFEST = "Microsoft.VisualStudio.Code.Manifest"
ASSET_DETAILS = "Microsoft.VisualStudio.Services.Content.Details"
ASSET_CHANGELOG = "Microsoft.VisualStudio.Services.Content.Changelog"

#: Marketplace filter types the VS Code client sends.
FILTER_SEARCH_TEXT = 10
FILTER_EXTENSION_NAME = 7


class GalleryError(Exception):
    """The package or the upstream answer is not acceptable; the message says why and holds no secrets."""


@dataclass(frozen=True)
class CuratedExtension:
    id: str  # ``publisher.name``, lower case
    #: Pin the exact version and its package hash; ``None`` follows the upstream's latest (and is reported as unpinned).
    version: str | None = None
    sha256: str | None = None
    note: str = ""

    @property
    def publisher(self) -> str:
        return self.id.split(".", 1)[0]

    @property
    def name(self) -> str:
        return self.id.split(".", 1)[1]


@dataclass(frozen=True)
class UpstreamVersion:
    version: str
    display_name: str
    description: str
    verified_publisher: bool
    engine: str = ""  # the ``engines.vscode`` range the extension declares
    dependencies: tuple[str, ...] = ()
    updated: str = "2026-01-01T00:00:00Z"


class ExtensionUpstream(Protocol):
    async def latest(self, ext_id: str) -> UpstreamVersion | None: ...

    async def fetch(self, ext_id: str, version: str) -> bytes: ...


class VsixStore(Protocol):
    def get(self, key: str) -> bytes | None: ...

    def put(self, key: str, data: bytes) -> None: ...


class MemoryVsixStore:
    def __init__(self) -> None:
        self.items: dict[str, bytes] = {}

    def get(self, key: str) -> bytes | None:
        return self.items.get(key)

    def put(self, key: str, data: bytes) -> None:
        self.items[key] = data


def curated_from_json(text: str) -> tuple[CuratedExtension, ...]:
    rows = json.loads(text)
    out: list[CuratedExtension] = []
    for row in rows:
        ext_id = str(row["id"]).lower()
        if ext_id.count(".") < 1 or " " in ext_id or "/" in ext_id:
            raise ValueError(f"not an extension id: {ext_id!r}")
        out.append(
            CuratedExtension(ext_id, row.get("version"), row.get("sha256"), row.get("note", ""))
        )
    return tuple(out)


_MD_IMAGE = re.compile(r"!\[([^\]]*)\]\([^)]*\)")
_MD_IMAGE_REF = re.compile(r"!\[([^\]]*)\]\[[^\]]*\]")
_HTML_MEDIA = re.compile(
    r"<\s*(img|picture|source|video|audio|iframe|object|embed|link|script)\b[^>]*>", re.IGNORECASE
)


def strip_remote_content(markdown: bytes) -> bytes:
    """A readme or changelog without images and embeds. The viewer would fetch each one from whatever host the author named, which
    tells that host who opened the page, and the page's own origin is the only one it may call. Links stay; their text stays."""
    text = markdown.decode("utf-8", "replace")
    text = _MD_IMAGE.sub(lambda m: f"[image: {m.group(1)}]" if m.group(1) else "", text)
    text = _MD_IMAGE_REF.sub(lambda m: f"[image: {m.group(1)}]" if m.group(1) else "", text)
    return _HTML_MEDIA.sub("", text).encode("utf-8")


def default_curated() -> tuple[CuratedExtension, ...]:
    """The list shipped with CodeSPY: ids only until the nightly smoke suite pins versions and hashes."""
    return curated_from_json((Path(__file__).parent / "curated.json").read_text("utf-8"))


def _read_zip_entry(archive: zipfile.ZipFile, wanted: str) -> bytes | None:
    for info in archive.infolist():
        if info.filename.lower() == wanted:
            if info.file_size > MAX_ENTRY_BYTES:
                raise GalleryError(f"{info.filename} is too large")
            return archive.read(info)
    return None


def check_package(data: bytes, ext: CuratedExtension, version: str) -> None:
    """Refuse a package that is not the extension and version asked for, or is not a readable zip."""
    if len(data) > MAX_VSIX_BYTES:
        raise GalleryError("the package is larger than the limit")
    digest = hashlib.sha256(data).hexdigest()
    if ext.sha256 is not None and digest != ext.sha256.lower():
        raise GalleryError("the package does not match its pinned hash")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            raw = _read_zip_entry(archive, "extension/package.json")
    except zipfile.BadZipFile:
        raise GalleryError("the package is not a zip file") from None
    if raw is None:
        raise GalleryError("the package has no extension/package.json")
    try:
        manifest = json.loads(raw)
        named = f"{manifest['publisher']}.{manifest['name']}".lower()
        found_version = str(manifest["version"])
    except (ValueError, KeyError, TypeError):
        raise GalleryError("the package manifest is unreadable") from None
    if named != ext.id or found_version != version:
        raise GalleryError("the package manifest names a different extension or version")


class Gallery:
    def __init__(
        self,
        curated: tuple[CuratedExtension, ...],
        upstream: ExtensionUpstream,
        store: VsixStore,
        *,
        fallback_base: str | None = None,
    ) -> None:
        self._curated = {c.id: c for c in curated}
        self._upstream = upstream
        self._store = store
        #: Where the dev container's server can reach this gallery. The client tries the first address (its own origin) and then
        #: this one, and the server runs the download, so it is the container that needs an address it can reach.
        self._fallback_base = fallback_base.rstrip("/") if fallback_base else None

    def is_curated(self, ext_id: str) -> bool:
        return ext_id.lower() in self._curated

    async def query(self, body: dict[str, Any], *, asset_base: str) -> dict[str, Any]:
        """The Marketplace ``extensionquery`` answer for the curated extensions the filter selects."""
        wanted_ids: list[str] = []
        text = ""
        page_size = 50
        for flt in body.get("filters", [])[:4]:
            page_size = min(int(flt.get("pageSize", page_size)), PAGE_SIZE_LIMIT)
            for crit in flt.get("criteria", [])[:20]:
                kind, value = crit.get("filterType"), str(crit.get("value", "")).lower()
                if kind == FILTER_EXTENSION_NAME:
                    wanted_ids.append(value)
                elif kind == FILTER_SEARCH_TEXT:
                    text = value.strip()
        if wanted_ids:
            chosen = [self._curated[i] for i in wanted_ids if i in self._curated]
        else:
            chosen = [c for c in self._curated.values() if text in c.id or not text]
        extensions = []
        for ext in chosen[:page_size]:
            rendered = await self._render(ext, asset_base.rstrip("/"))
            if rendered is not None:
                extensions.append(rendered)
        return {
            "results": [
                {
                    "extensions": extensions,
                    "resultMetadata": [
                        {
                            "metadataType": "ResultCount",
                            "metadataItems": [{"name": "TotalCount", "count": len(extensions)}],
                        }
                    ],
                }
            ]
        }

    async def _render(self, ext: CuratedExtension, asset_base: str) -> dict[str, Any] | None:
        latest = await self._upstream.latest(ext.id)
        if latest is None:
            return None
        version = ext.version or latest.version
        tail = f"/assets/{ext.publisher}/{ext.name}/{version}"
        base = asset_base + tail
        fallback = (self._fallback_base or asset_base) + tail
        return {
            "extensionId": hashlib.sha1(ext.id.encode(), usedforsecurity=False).hexdigest()[:16],
            "extensionName": ext.name,
            "displayName": latest.display_name or ext.name,
            "shortDescription": latest.description,
            "flags": "validated",
            "publisher": {
                "publisherId": hashlib.sha1(
                    ext.publisher.encode(), usedforsecurity=False
                ).hexdigest()[:16],
                "publisherName": ext.publisher,
                "displayName": ext.publisher,
                "flags": "verified" if latest.verified_publisher else "",
            },
            "versions": [
                {
                    "version": version,
                    "flags": "validated",
                    "lastUpdated": latest.updated,
                    "assetUri": base,
                    "fallbackAssetUri": fallback,
                    "files": [
                        {"assetType": kind, "source": f"{base}/{kind}"}
                        for kind in (ASSET_VSIX, ASSET_MANIFEST, ASSET_DETAILS, ASSET_CHANGELOG)
                    ],
                    # the client decides compatibility from these, not from the package
                    "properties": [
                        {"key": "Microsoft.VisualStudio.Code.Engine", "value": latest.engine},
                        {
                            "key": "Microsoft.VisualStudio.Code.ExtensionDependencies",
                            "value": ",".join(latest.dependencies),
                        },
                        {"key": "Microsoft.VisualStudio.Code.ExtensionPack", "value": ""},
                    ],
                }
            ],
            "statistics": [],
            "categories": [],
            "tags": [],
        }

    async def package(self, ext_id: str, version: str) -> bytes | None:
        """The checked package bytes, fetched once and kept by hash; ``None`` for anything not on the curated list."""
        ext = self._curated.get(ext_id.lower())
        if ext is None or (ext.version is not None and ext.version != version):
            return None
        index_key = f"index/{ext.id}@{version}"
        known = ext.sha256.lower().encode() if ext.sha256 else self._store.get(index_key)
        if known is not None:
            data = self._store.get(f"sha256/{known.decode(errors='replace')}")
            if data is not None and hashlib.sha256(data).hexdigest().encode() == known:
                return data
        data = await self._upstream.fetch(ext.id, version)
        check_package(data, ext, version)
        digest = hashlib.sha256(data).hexdigest()
        self._store.put(f"sha256/{digest}", data)
        self._store.put(index_key, digest.encode())
        return data

    async def asset(self, ext_id: str, version: str, asset_type: str) -> tuple[bytes, str] | None:
        """A named part of the package: the package itself, its manifest, readme or changelog, with a content type."""
        data = await self.package(ext_id, version)
        if data is None:
            return None
        if asset_type == ASSET_VSIX:
            return data, "application/octet-stream"
        wanted = {
            ASSET_MANIFEST: ("extension/package.json", "application/json"),
            ASSET_DETAILS: ("extension/readme.md", "text/markdown"),
            ASSET_CHANGELOG: ("extension/changelog.md", "text/markdown"),
        }.get(asset_type)
        if wanted is None:
            return None
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            part = _read_zip_entry(archive, wanted[0])
        if part is None:
            return None
        if asset_type in {ASSET_DETAILS, ASSET_CHANGELOG}:
            part = strip_remote_content(part)
        return part, wanted[1]


class DirectoryVsixStore:
    """Packages on disk, one file per key. File names are the hash of the key, so a key can never name a path."""

    def __init__(self, root: Path) -> None:
        self._root = root
        root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        return self._root / hashlib.sha256(key.encode()).hexdigest()

    def get(self, key: str) -> bytes | None:
        try:
            return self._path(key).read_bytes()
        except FileNotFoundError:
            return None

    def put(self, key: str, data: bytes) -> None:
        target = self._path(key)
        temporary = target.with_suffix(".part")
        temporary.write_bytes(data)
        temporary.replace(target)
