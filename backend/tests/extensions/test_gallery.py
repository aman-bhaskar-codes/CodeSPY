# ruff: noqa: E501
"""The curated extension gallery: Marketplace answers for allowlisted extensions only, checked packages, cached by hash."""

import hashlib
import io
import json
import re
import zipfile

import httpx
import pytest
from app.adapters.extensions_openvsx import OpenVsxUpstream
from app.api.gallery_routes import PREFIX, register_gallery_routes
from app.services.extensions.gallery import (
    ASSET_DETAILS,
    ASSET_MANIFEST,
    ASSET_VSIX,
    CuratedExtension,
    Gallery,
    GalleryError,
    MemoryVsixStore,
    UpstreamVersion,
    check_package,
    curated_from_json,
    default_curated,
    strip_remote_content,
)
from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient


def vsix(publisher="acme", name="tool", version="1.2.3", readme=b"# hi"):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr(
            "extension/package.json",
            json.dumps({"publisher": publisher, "name": name, "version": version}),
        )
        if readme is not None:
            z.writestr("extension/readme.md", readme)
    return out.getvalue()


class FakeUpstream:
    def __init__(self, packages):
        self.packages = packages  # {id: (UpstreamVersion, bytes)}
        self.fetches = 0

    async def latest(self, ext_id):
        item = self.packages.get(ext_id)
        return item[0] if item else None

    async def fetch(self, ext_id, version):
        self.fetches += 1
        return self.packages[ext_id][1]


def make(curated=None, packages=None):
    upstream = FakeUpstream(
        packages
        or {
            "acme.tool": (UpstreamVersion("1.2.3", "Tool", "does things", True, "^1.100.0"), vsix())
        }
    )
    gallery = Gallery(
        curated or (CuratedExtension("acme.tool"),),
        upstream,
        MemoryVsixStore(),
    )
    return gallery, upstream


def client(gallery, allow=True, key=None):
    app = FastAPI()

    async def authorize(request: Request) -> None:
        if not allow:
            raise HTTPException(401, "sign in")

    register_gallery_routes(app, gallery, authorize=authorize, key=key)
    return TestClient(app)


QUERY = {"filters": [{"criteria": [{"filterType": 7, "value": "acme.tool"}], "pageSize": 1}]}


def test_every_shipped_entry_is_pinned_to_a_version_and_a_package_hash():
    for item in default_curated():
        assert item.version and re.fullmatch(r"[0-9a-f]{64}", item.sha256 or ""), item.id


def test_the_shipped_list_parses_and_has_only_plain_ids():
    items = default_curated()
    assert len(items) >= 5 and all(i.id == i.id.lower() and "." in i.id for i in items)
    with pytest.raises(ValueError, match="not an extension id"):
        curated_from_json('[{"id": "no-dot"}]')


def test_a_curated_extension_is_answered_with_asset_links_the_server_follows():
    http = client(make()[0])
    body = http.post(f"{PREFIX}/extensionquery", json=QUERY).json()
    ext = body["results"][0]["extensions"][0]
    version = ext["versions"][0]
    assert ext["publisher"]["publisherName"] == "acme" and ext["extensionName"] == "tool"
    assert (
        version["assetUri"]
        == "http://testserver/api/v1/extensions/gallery/assets/acme/tool/1.2.3"
        == version["fallbackAssetUri"]
    )
    assert body["results"][0]["resultMetadata"][0]["metadataItems"][0]["count"] == 1
    sources = {f["assetType"]: f["source"] for f in version["files"]}
    assert (
        sources[ASSET_MANIFEST] == version["assetUri"] + "/" + ASSET_MANIFEST
    )  # the client lists assets from here
    props = {p["key"]: p["value"] for p in version["properties"]}
    assert (
        props["Microsoft.VisualStudio.Code.Engine"] == "^1.100.0"
    )  # without it the client calls the extension incompatible


def test_an_extension_that_is_not_on_the_list_is_not_found_by_name_search_or_download():
    http = client(make()[0])
    other = {"filters": [{"criteria": [{"filterType": 7, "value": "evil.tool"}]}]}
    assert (
        http.post(f"{PREFIX}/extensionquery", json=other).json()["results"][0]["extensions"] == []
    )
    search = {"filters": [{"criteria": [{"filterType": 10, "value": "zzz"}]}]}
    assert (
        http.post(f"{PREFIX}/extensionquery", json=search).json()["results"][0]["extensions"] == []
    )
    assert http.get(f"{PREFIX}/assets/evil/tool/1.0.0/{ASSET_VSIX}").status_code == 404


def test_the_package_manifest_and_readme_come_from_one_fetch_that_is_kept_by_hash():
    gallery, upstream = make()
    http = client(gallery)
    package = http.get(f"{PREFIX}/assets/acme/tool/1.2.3/{ASSET_VSIX}?redirect=true&install=true")
    assert package.status_code == 200 and package.content == vsix()
    assert (
        json.loads(http.get(f"{PREFIX}/assets/acme/tool/1.2.3/{ASSET_MANIFEST}").content)["name"]
        == "tool"
    )
    assert http.get(f"{PREFIX}/assets/acme/tool/1.2.3/{ASSET_DETAILS}").content == b"# hi"
    assert (
        http.get(
            f"{PREFIX}/assets/acme/tool/1.2.3/Microsoft.VisualStudio.Services.Icons.Default"
        ).status_code
        == 404
    )
    assert upstream.fetches == 1  # later requests are served from the store
    assert gallery._store.get(f"sha256/{hashlib.sha256(vsix()).hexdigest()}") == vsix()


def test_a_package_that_names_another_extension_or_version_or_hash_is_refused():
    ext = CuratedExtension("acme.tool")
    check_package(vsix(), ext, "1.2.3")
    for bad, why in (
        (vsix(publisher="evil"), "different extension"),
        (vsix(version="9.9.9"), "different extension"),
        (b"not a zip", "not a zip"),
    ):
        with pytest.raises(GalleryError, match=why):
            check_package(bad, ext, "1.2.3")
    with pytest.raises(GalleryError, match="pinned hash"):
        check_package(vsix(), CuratedExtension("acme.tool", sha256="0" * 64), "1.2.3")
    check_package(
        vsix(), CuratedExtension("acme.tool", sha256=hashlib.sha256(vsix()).hexdigest()), "1.2.3"
    )
    with pytest.raises(GalleryError, match=r"no extension/package\.json"):
        check_package(
            zipfile.ZipFile(io.BytesIO(), "w") and b"PK\x05\x06" + b"\0" * 18, ext, "1.2.3"
        )


def test_a_pinned_version_is_the_only_version_served_and_a_bad_upstream_package_is_a_bad_gateway():
    pinned = CuratedExtension("acme.tool", version="1.2.3")
    gallery, _ = make((pinned,))
    http = client(gallery)
    assert http.get(f"{PREFIX}/assets/acme/tool/2.0.0/{ASSET_VSIX}").status_code == 404
    poisoned, _ = make(
        packages={"acme.tool": (UpstreamVersion("1.2.3", "Tool", "", True), vsix(publisher="evil"))}
    )
    assert client(poisoned).get(f"{PREFIX}/assets/acme/tool/1.2.3/{ASSET_VSIX}").status_code == 502


def test_a_changed_pin_takes_precedence_over_the_cached_version_index():
    expected = vsix()
    expected_hash = hashlib.sha256(expected).hexdigest()
    pinned = CuratedExtension("acme.tool", version="1.2.3", sha256=expected_hash)
    gallery, upstream = make(
        (pinned,), {"acme.tool": (UpstreamVersion("1.2.3", "Tool", "", True), expected)}
    )
    old_package = vsix(publisher="other")
    old_hash = hashlib.sha256(old_package).hexdigest()
    gallery._store.put("index/acme.tool@1.2.3", old_hash.encode())
    gallery._store.put(f"sha256/{old_hash}", old_package)
    gallery._store.put(f"sha256/{expected_hash}", old_package)

    response = client(gallery).get(f"{PREFIX}/assets/acme/tool/1.2.3/{ASSET_VSIX}")

    assert response.status_code == 200
    assert response.content == expected
    assert upstream.fetches == 1


def test_every_route_asks_the_caller_first_and_bad_queries_are_rejected():
    http = client(make()[0], allow=False)
    assert http.post(f"{PREFIX}/extensionquery", json=QUERY).status_code == 401
    assert http.get(f"{PREFIX}/control").status_code == 401
    assert http.get(f"{PREFIX}/assets/acme/tool/1.2.3/{ASSET_VSIX}").status_code == 401
    open_http = client(make()[0])
    assert open_http.post(f"{PREFIX}/extensionquery", content=b"nope").status_code == 400
    assert open_http.post(f"{PREFIX}/extensionquery", json=[1]).status_code == 400
    assert (
        open_http.post(f"{PREFIX}/extensionquery", content=b"{" + b" " * 20000 + b"}").status_code
        == 413
    )
    assert open_http.get(f"{PREFIX}/control").json() == {}


async def test_open_vsx_is_asked_only_on_its_own_host_and_never_for_a_foreign_download_address():
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        if request.url.path == "/api/acme/tool":
            return httpx.Response(
                200,
                json={
                    "version": "1.2.3",
                    "displayName": "Tool",
                    "description": "d",
                    "verified": True,
                },
            )
        if request.url.path == "/api/acme/tool/1.2.3":
            return httpx.Response(
                200, json={"files": {"download": "https://open-vsx.org/files/tool.vsix"}}
            )
        if request.url.path == "/api/acme/evil/1.0.0":
            return httpx.Response(
                200, json={"files": {"download": "https://attacker.example/x.vsix"}}
            )
        if request.url.path == "/files/tool.vsix":
            return httpx.Response(200, content=vsix())
        return httpx.Response(404)

    upstream = OpenVsxUpstream(httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    latest = await upstream.latest("acme.tool")
    assert latest is not None and latest.version == "1.2.3" and latest.verified_publisher
    assert await upstream.fetch("acme.tool", "1.2.3") == vsix()
    assert await upstream.latest("acme.missing") is None
    with pytest.raises(GalleryError, match="own host"):
        await upstream.fetch("acme.evil", "1.0.0")
    assert all("attacker.example" not in url for url in seen)


def test_the_servers_address_carries_a_secret_and_hands_out_links_under_that_same_address():
    key = "k" * 32
    http = client(make()[0], allow=False, key=key)
    base = f"/api/v1/extensions/gallery-key/{key}"
    body = http.post(f"{base}/extensionquery", json=QUERY).json()
    assert (
        body["results"][0]["extensions"][0]["versions"][0]["assetUri"]
        == f"http://testserver{base}/assets/acme/tool/1.2.3"
    )
    assert http.get(f"{base}/assets/acme/tool/1.2.3/{ASSET_VSIX}").status_code == 200
    wrong = "/api/v1/extensions/gallery-key/" + "x" * 32
    assert http.post(f"{wrong}/extensionquery", json=QUERY).status_code == 404
    assert (
        http.get(f"{PREFIX}/control").status_code == 401
    )  # the browser address still needs a sign-in
    with pytest.raises(ValueError, match="at least 24"):
        client(make()[0], key="short")


def test_packages_on_disk_are_found_by_key_and_a_hostile_key_cannot_name_a_path(tmp_path):
    from app.services.extensions.gallery import DirectoryVsixStore

    store = DirectoryVsixStore(tmp_path / "g")
    store.put("sha256/abc", b"data")
    assert store.get("sha256/abc") == b"data" and store.get("sha256/zzz") is None
    store.put("index/../../escape@1", b"x")
    assert not (tmp_path / "escape@1").exists() and len(list((tmp_path / "g").iterdir())) == 2


async def test_a_download_redirect_is_followed_only_to_the_registrys_content_host():
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/api/acme/tool/1.2.3":
            return httpx.Response(
                200, json={"files": {"download": "https://open-vsx.org/f/a.vsix"}}
            )
        if path == "/f/a.vsix":
            return httpx.Response(
                302, headers={"location": "https://openvsx.eclipsecontent.org/a.vsix"}
            )
        if request.url.host == "openvsx.eclipsecontent.org":
            return httpx.Response(200, content=vsix())
        if path == "/api/acme/evil/1.0.0":
            return httpx.Response(
                200, json={"files": {"download": "https://open-vsx.org/f/b.vsix"}}
            )
        if path == "/f/b.vsix":
            return httpx.Response(302, headers={"location": "https://attacker.example/b.vsix"})
        return httpx.Response(404)

    upstream = OpenVsxUpstream(httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    assert await upstream.fetch("acme.tool", "1.2.3") == vsix()
    with pytest.raises(GalleryError, match="not the registry's own"):
        await upstream.fetch("acme.evil", "1.0.0")


def test_only_the_two_search_paths_skip_the_anti_forgery_header():
    from app.api.gallery_routes import is_gallery_query

    assert is_gallery_query(f"{PREFIX}/extensionquery")
    assert is_gallery_query("/api/v1/extensions/gallery-key/abc/extensionquery")
    assert not is_gallery_query(f"{PREFIX}/assets/a/b/1/x")
    assert not is_gallery_query("/api/v1/agent-sessions/extensionquery")
    assert not is_gallery_query("/api/v1/extensions/gallery-keyx/extensionquery")


async def test_the_servers_fallback_address_is_handed_out_next_to_the_clients_own():
    upstream = FakeUpstream(
        {"acme.tool": (UpstreamVersion("1.2.3", "Tool", "", True, "^1.100.0"), vsix())}
    )
    gallery = Gallery(
        (CuratedExtension("acme.tool"),),
        upstream,
        MemoryVsixStore(),
        fallback_base="http://host.docker.internal:8000/g/",
    )
    body = await gallery.query(QUERY, asset_base="http://127.0.0.1:5173/g")
    version = body["results"][0]["extensions"][0]["versions"][0]
    assert version["assetUri"] == "http://127.0.0.1:5173/g/assets/acme/tool/1.2.3"
    assert (
        version["fallbackAssetUri"] == "http://host.docker.internal:8000/g/assets/acme/tool/1.2.3"
    )


def test_readme_images_and_embeds_are_removed_but_text_and_links_stay():
    source = b"# T\n![build](https://img.shields.io/x.svg) [docs](https://example.com)\n<img src='https://t.example/p.png'> ![ref][r]\n<iframe src=x></iframe>\n\n[r]: https://t.example/r.png"
    out = strip_remote_content(source).decode()
    assert (
        "shields.io" not in out and "<img" not in out and "<iframe" not in out and "![" not in out
    )
    assert "[image: build]" in out and "[docs](https://example.com)" in out and "# T" in out


def test_the_readme_the_gallery_serves_has_no_remote_images():
    gallery, _ = make(
        packages={
            "acme.tool": (
                UpstreamVersion("1.2.3", "Tool", "", True),
                vsix(readme=b"hi ![b](https://x.example/b.svg)"),
            )
        }
    )
    served = client(gallery).get(f"{PREFIX}/assets/acme/tool/1.2.3/{ASSET_DETAILS}").content
    assert b"x.example" not in served and b"hi" in served
