"""The page fetcher refuses what must not leave the machine and bounds what comes back."""

import httpx
import pytest
from app.services.research.fetch import FetchRefused, fetch_page, is_public

PUBLIC = "93.184.216.34"


def resolver(mapping):
    async def resolve(host):
        return mapping.get(host, [PUBLIC])

    return resolve


def serving(body, *, content_type="text/html", status=200, headers=None):
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            status, content=body, headers={"content-type": content_type, **(headers or {})}
        )

    return httpx.MockTransport(handler), seen


@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1",
        "10.0.0.5",
        "192.168.1.1",
        "172.16.0.9",
        "169.254.169.254",
        "100.64.0.1",
        "0." + "0.0.0",
        "::1",
        "fe80::1",
        "::ffff:127.0.0.1",
        "224.0.0.1",
        "not-an-ip",
    ],
)
def test_non_public_addresses_are_refused(address):
    assert not is_public(address)


def test_public_addresses_pass():
    assert is_public(PUBLIC) and is_public("2606:4700:4700::1111")


@pytest.mark.parametrize(
    ("url", "code"),
    [
        ("file:///etc/passwd", "scheme_refused"),
        ("ftp://example.com/x", "scheme_refused"),
        ("http://user:pw@example.com/", "credentials_refused"),
        ("http://example.com:8080/", "port_refused"),
        ("http://127.0.0.1/", "address_refused"),
        ("http://169.254.169.254/latest/meta-data/", "address_refused"),
        ("http://[::1]/", "address_refused"),
        ("http://" + "a" * 2100, "url_too_long"),
    ],
)
async def test_refused_before_any_request(url, code):
    transport, seen = serving(b"x")
    with pytest.raises(FetchRefused) as refused:
        await fetch_page(url, resolver=resolver({}), transport=transport)
    assert refused.value.code == code and not seen


async def test_a_name_that_resolves_to_a_private_address_is_refused():
    transport, seen = serving(b"x")
    with pytest.raises(FetchRefused, match="address_refused"):
        await fetch_page(
            "https://evil.test/",
            resolver=resolver({"evil.test": [PUBLIC, "10.0.0.1"]}),
            transport=transport,
        )
    assert not seen


async def test_a_redirect_into_a_private_address_is_refused():
    transport, seen = serving(b"", status=302, headers={"location": "http://169.254.169.254/"})
    with pytest.raises(FetchRefused, match="address_refused"):
        await fetch_page("https://ok.test/", resolver=resolver({}), transport=transport)
    assert len(seen) == 1


async def test_redirects_are_limited():
    transport, _ = serving(b"", status=302, headers={"location": "https://ok.test/again"})
    with pytest.raises(FetchRefused, match="too_many_redirects"):
        await fetch_page("https://ok.test/", resolver=resolver({}), transport=transport)


async def test_the_connection_goes_to_the_checked_address_with_the_host_name():
    transport, seen = serving(
        b"<html><body><h1>Docs</h1><script>steal()</script><p>Hello</p></body></html>"
    )
    page = await fetch_page("https://docs.test/a?b=1", resolver=resolver({}), transport=transport)
    assert str(seen[0].url).startswith(f"https://{PUBLIC}/a?b=1")
    assert seen[0].headers["host"] == "docs.test"
    assert page.text == "Docs\nHello" and "steal" not in page.text
    assert len(page.sha256) == 64 and page.final_url == "https://docs.test/a?b=1"


async def test_other_content_types_are_refused():
    transport, _ = serving(b"\x7fELF", content_type="application/octet-stream")
    with pytest.raises(FetchRefused, match="content_type_refused"):
        await fetch_page("https://ok.test/f", resolver=resolver({}), transport=transport)


async def test_big_answers_are_cut_and_marked():
    transport, _ = serving(b"word " * 100_000, content_type="text/plain")
    page = await fetch_page("https://ok.test/big", resolver=resolver({}), transport=transport)
    assert page.truncated and len(page.text) <= 60_000
