import pytest
from app.services.agent.tools import preview_assets as assets
from app.services.agent.tools.preview_assets import gather_resources, local_path


@pytest.mark.parametrize(
    ("reference", "base", "expected"),
    [
        ("/style.css", "/", "/style.css"),
        ("style.css", "/", "/style.css"),
        ("img/a.png?v=2#x", "/", "/img/a.png"),
        ("../fonts/a.woff2", "/css/site.css", "/fonts/a.woff2"),
        ("../../x.png", "/css/site.css", None),
        ("font.woff2", "/css/site.css", "/css/font.woff2"),
        ("/a/./b.png", "/", "/a/b.png"),
        ("https://example.com/a.css", "/", None),
        ("//example.com/a.css", "/", None),
        ("javascript:alert(1)", "/", None),
        ("data:image/png;base64,AAAA", "/", None),
        ("/api/notes", "/", None),
        ("/a/../../etc/passwd", "/", None),
        ("a\\b.css", "/", None),
        ("", "/", None),
        ("/", "/", None),
        ("/" + "a" * 600, "/", None),
    ],
)
def test_only_safe_same_origin_references_become_paths(reference, base, expected):
    assert local_path(reference, base) == expected


def served(files: dict[str, tuple[str, bytes]]):
    asked: list[str] = []

    async def fetch(path: str):
        asked.append(path)
        if path not in files:
            return 404, "text/plain", b""
        content_type, body = files[path]
        return 200, content_type, body

    return fetch, asked


async def test_linked_styles_scripts_and_images_are_collected_and_stylesheets_are_followed():
    html = (
        b'<link rel="stylesheet" href="style.css"><script src="/app.js"></script>'
        b'<img src="img/hero.png"><a href="/other.html">x</a>'
    )
    fetch, asked = served(
        {
            "/style.css": (
                "text/css; charset=utf-8",
                b"body{background:url('img/bg.png')} @font-face{src:url(/fonts/a.woff2)}",
            ),
            "/app.js": ("text/javascript", b"1"),
            "/img/hero.png": ("image/png", b"png"),
            "/img/bg.png": ("image/png", b"bg"),
            "/fonts/a.woff2": ("font/woff2", b"f"),
        }
    )
    found, missing = await gather_resources(html, fetch)
    assert sorted(r.path for r in found) == [
        "/app.js",
        "/fonts/a.woff2",
        "/img/bg.png",
        "/img/hero.png",
        "/style.css",
    ]
    assert missing == [] and "/other.html" not in asked


async def test_a_file_the_page_needs_but_the_preview_cannot_serve_is_reported_not_dropped():
    html = b'<link rel="stylesheet" href="/missing.css"><img src="/ok.png"><img src="/page.html">'
    fetch, _ = served({"/ok.png": ("image/png", b"x"), "/page.html": ("text/html", b"<p>")})
    found, missing = await gather_resources(html, fetch)
    assert [r.path for r in found] == ["/ok.png"]
    assert missing == ["/missing.css", "/page.html"]  # wrong type is a miss too


async def test_external_and_api_references_are_never_fetched():
    html = (
        b'<img src="https://example.com/a.png"><script src="//cdn.example/x.js"></script>'
        b'<img src="/api/secret"><img src="data:image/png;base64,AA==">'
    )
    fetch, asked = served({})
    assert await gather_resources(html, fetch) == ([], [])
    assert asked == []


async def test_a_page_that_refers_to_the_same_file_twice_fetches_it_once():
    html = b'<img src="/a.png"><img src="a.png"><img src="/a.png?v=1">'
    fetch, asked = served({"/a.png": ("image/png", b"x")})
    found, _ = await gather_resources(html, fetch)
    assert len(found) == 1 and asked == ["/a.png"]


async def test_size_and_count_limits_turn_extra_files_into_misses(monkeypatch):
    monkeypatch.setattr(assets, "MAX_ASSETS", 2)
    monkeypatch.setattr(assets, "MAX_ASSET_BYTES", 10)
    monkeypatch.setattr(assets, "MAX_TOTAL_BYTES", 12)
    html = b'<img src="/a.png"><img src="/big.png"><img src="/b.png"><img src="/c.png">'
    fetch, _ = served(
        {
            "/a.png": ("image/png", b"123456"),
            "/big.png": ("image/png", b"x" * 11),
            "/b.png": ("image/png", b"123456"),
            "/c.png": ("image/png", b"1"),
        }
    )
    found, missing = await gather_resources(html, fetch)
    assert [r.path for r in found] == ["/a.png", "/b.png"]
    assert missing == ["/big.png", "/c.png"]


async def test_an_unreachable_preview_makes_every_reference_a_miss():
    async def fetch(path: str):
        return None

    found, missing = await gather_resources(b'<img src="/a.png">', fetch)
    assert found == [] and missing == ["/a.png"]


def test_the_payload_keeps_the_first_line_small_and_sends_each_file_on_its_own_line():
    import base64
    import json

    from app.adapters.sandbox.browser_actions import build_payload
    from app.services.agent.tools.browser_actions import BrowserAction
    from app.services.agent.tools.preview_assets import Resource

    big = Resource("/hero.jpg", "image/jpeg", b"j" * 2_000_000)
    css = Resource("/s.css", "text/css", b"body{}")
    payload = build_payload(
        b"<html></html>", [BrowserAction(action="observe")], live=False, resources=[big, css]
    )
    first, *files, trailing = payload.split(b"\n")
    assert trailing == b"" and len(first) < 1_000 and len(files) == 2
    manifest = json.loads(first)["resources"]
    assert manifest == [
        {"path": "/hero.jpg", "type": "image/jpeg", "size": 2_000_000},
        {"path": "/s.css", "type": "text/css", "size": 6},
    ]
    assert base64.b64decode(files[1]) == b"body{}"
