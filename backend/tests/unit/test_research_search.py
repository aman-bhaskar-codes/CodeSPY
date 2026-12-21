"""The search client keeps a few bounded http(s) results and fails visibly when the service does."""

import httpx
import pytest
from app.services.research.search import SearchUnavailable, SearxSearch


def client(handler) -> SearxSearch:
    return SearxSearch("http://searx.internal:8080", transport=httpx.MockTransport(handler))


async def test_results_are_bounded_cleaned_and_limited_to_http_urls():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(request.url.params)
        items = [
            {"title": "  A   page ", "url": "https://a.example/x", "content": "c" * 900},
            {"title": "js", "url": "javascript:alert(1)", "content": ""},
            {"title": "creds", "url": "https://u:p@a.example/", "content": ""},
            "junk",
        ] + [{"title": f"t{n}", "url": f"https://e.example/{n}"} for n in range(20)]
        return httpx.Response(200, json={"results": items})

    results = await client(handler).search("python  asyncio   timeout")
    assert seen["q"] == "python asyncio timeout" and seen["format"] == "json"
    assert len(results) == 8
    assert results[0].title == "A page" and len(results[0].snippet) == 300
    assert all(r.url.startswith("https://") and "@" not in r.url for r in results)


@pytest.mark.parametrize("response", [httpx.Response(503), httpx.Response(200, text="<html>")])
async def test_a_bad_answer_is_unavailable_not_empty(response):
    with pytest.raises(SearchUnavailable):
        await client(lambda request: response).search("anything")


async def test_an_unreachable_service_is_unavailable():
    def boom(request):
        raise httpx.ConnectError("down")

    with pytest.raises(SearchUnavailable):
        await client(boom).search("anything")


def test_the_address_must_be_a_plain_origin():
    for bad in ("ftp://x", "http://x/path", "searx"):
        with pytest.raises(ValueError):
            SearxSearch(bad)


async def test_an_empty_query_asks_nothing():
    def never(request):
        raise AssertionError("no request expected")

    assert await client(never).search("   ") == []
