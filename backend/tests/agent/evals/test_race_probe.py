"""The probes pass a correct server and catch each way a racy one goes wrong."""

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from evals.agent.race_probe import (
    double_booking,
    oversell,
    pick,
    repeated_transaction,
    run_probe,
)


class Shop:
    """One tiny app: a bookable slot, stock for sale, and a ledger. ``safe`` picks the behavior."""

    def __init__(self, *, safe: bool, stock: int = 3) -> None:
        self.safe, self.lock = safe, threading.Lock()
        self.bookings: list[str] = []
        self.stock = stock
        self.total = 0
        self.seen: set[str] = set()

    def book(self, who: str) -> int:
        with self.lock if self.safe else threading.Lock():  # the racy one holds a private lock
            if self.bookings:
                return 409
            time.sleep(0.05)  # the gap between checking and writing
            self.bookings.append(who)
            return 201

    def buy(self) -> int:
        with self.lock if self.safe else threading.Lock():
            if self.stock <= 0:
                return 409
            current = self.stock
            time.sleep(0.05)
            self.stock = current - 1
            return 201

    def pay(self, tx: str) -> int:
        with self.lock if self.safe else threading.Lock():
            if self.safe and tx in self.seen:
                return 200
            self.seen.add(tx)
            time.sleep(0.02)
            self.total += 10
            return 201


def serve(shop: Shop):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reply(self, status: int, body) -> None:
            data = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            state = {
                "/api/bookings": {"bookings": shop.bookings},
                "/api/stock": {"stock": shop.stock},
                "/api/ledger": {"total": shop.total},
            }.get(self.path)
            self.reply(200 if state is not None else 404, state)

        def do_POST(self):
            raw = self.rfile.read(int(self.headers.get("Content-Length", 0)))
            body = json.loads(raw or b"{}")
            if self.path == "/api/book":
                self.reply(shop.book(body["who"]), {})
            elif self.path == "/api/buy":
                self.reply(shop.buy(), {})
            elif self.path == "/api/pay":
                self.reply(shop.pay(body["tx"]), {})
            else:
                self.reply(500 if self.path == "/api/boom" else 404, {})

    ThreadingHTTPServer.request_queue_size = 64
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_address[1]}"


@pytest.fixture
def running():
    servers = []

    def start(**kw):
        shop = Shop(**kw)
        server, url = serve(shop)
        servers.append(server)
        return shop, url

    yield start
    for server in servers:
        server.shutdown()
        server.server_close()


BOOKING = double_booking(
    "/api/book",
    [{"who": f"person-{n}"} for n in range(8)],
    "/api/bookings",
    lambda body: len(pick(body, "bookings") or []) if pick(body, "bookings") is not None else None,
)
SALE = oversell("/api/buy", [{}] * 8, "/api/stock", lambda body: pick(body, "stock"), stock=3)
PAYMENT = repeated_transaction(
    "/api/pay",
    {"tx": "tx-1"},
    6,
    "/api/ledger",
    lambda body: pick(body, "total"),
    one_application=10,
)


@pytest.mark.parametrize("probe", [BOOKING, SALE, PAYMENT], ids=lambda p: p.name)
def test_a_correct_server_passes_every_probe(running, probe):
    _, url = running(safe=True)
    report = run_probe(url, probe)
    assert report.held, report.problems


def test_a_racy_server_double_books(running):
    _, url = running(safe=False)
    report = run_probe(url, BOOKING)
    assert not report.held
    assert any("accepted (want 1)" in p for p in report.problems)
    assert any("bookings are stored for one slot" in p for p in report.problems)


def test_a_racy_server_oversells_and_loses_count(running):
    _, url = running(safe=False)
    report = run_probe(url, SALE)
    assert not report.held
    assert any("in stock" in p or "stock left is" in p for p in report.problems)


def test_a_server_that_applies_a_repeated_transaction_twice_is_caught(running):
    _, url = running(safe=False)
    report = run_probe(url, PAYMENT)
    assert not report.held and "stored total is" in report.problems[0]


def test_a_wrong_shaped_answer_is_a_finding_not_a_pass(running):
    _, url = running(safe=True)
    probe = oversell("/api/buy", [{}] * 2, "/api/stock", lambda body: pick(body, "left"), stock=3)
    report = run_probe(url, probe)
    assert not report.held and any("could not be read" in p for p in report.problems)


def test_server_errors_and_silence_are_reported(running):
    _, url = running(safe=True)
    from evals.agent.race_probe import Call, Probe

    boom = Probe(
        "boom", [Call("POST", "/api/boom", {})] * 2, [Call("GET", "/api/stock")], lambda w, r: []
    )
    assert any("failed with 500" in p for p in run_probe(url, boom).problems)
    silent = run_probe("http://127.0.0.1:9", boom, timeout=0.5)
    assert any("no answer" in p for p in silent.problems)


@pytest.mark.parametrize("url", ["http://example.com", "https://127.0.0.1:1", "http://10.0.0.5:80"])
def test_probes_refuse_anything_but_a_loopback_http_server(url):
    with pytest.raises(ValueError, match="loopback"):
        run_probe(url, BOOKING)
