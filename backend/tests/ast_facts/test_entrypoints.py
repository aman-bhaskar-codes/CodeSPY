# ruff: noqa: E501
"""Entrypoint detection from facts: routes, commands, consumers, schedules, events, pages and library exports."""

from app.analyzers.graph.build import FileEntry
from app.analyzers.graph.entrypoints import detect_entrypoints, route_group

from tests.ast_facts.test_call_sites import facts_for


def found(files):
    entries = [
        FileEntry(f.file_id, path, language, f)
        for path, (language, source) in files.items()
        for f in [facts_for(path, language, source)]
    ]
    return detect_entrypoints(entries)


def kinds(result):
    return {(e.kind, e.name) for e in result}


def test_route_groups_skip_prefixes_versions_and_parameters():
    assert route_group("/api/v1/orders/{id}") == "orders"
    assert route_group("/orders/<id>") == "orders"
    assert route_group("/:id/items") == "items"
    assert route_group("/") == "root"
    assert route_group("/api/v2") == "root"


def test_flask_routes_and_a_gin_router_and_a_spring_controller():
    result = found(
        {
            "app/api.py": (
                "python",
                'from flask import Flask\napp = Flask(__name__)\n\n@app.route("/orders/<id>")\ndef get_order(id):\n    return id\n\n@app.get("/health")\ndef health():\n    return "ok"\n',
            ),
            "cmd/main.go": (
                "go",
                'package main\n\nimport "github.com/gin-gonic/gin"\n\nfunc main() {\n\tr := gin.Default()\n\tr.GET("/users", listUsers)\n\tr.POST("/hooks/webhook", receive)\n}\n\nfunc listUsers(c *gin.Context) {}\nfunc receive(c *gin.Context) {}\n',
            ),
            "demo/OwnerController.java": (
                "java",
                'package demo;\nimport org.springframework.web.bind.annotation.*;\n@RestController\n@RequestMapping("/api/owners")\npublic class OwnerController {\n    @GetMapping("/{id}")\n    public String show(int id) { return ""; }\n}\n',
            ),
        }
    )
    k = kinds(result)
    assert ("http_route", "GET /orders/<id>") in k and ("http_route", "GET /health") in k
    assert ("http_route", "GET /users") in k and ("http_route", "GET /api/owners/{id}") in k
    assert (
        "event_handler",
        "POST /hooks/webhook",
    ) in k  # a webhook route is an event handler, not a page of the API
    assert ("cli", "cmd (command)") in k or any(
        e.kind == "cli" and e.handler == "cmd.main" for e in result
    )
    users = next(e for e in result if e.name == "GET /users")
    assert users.handler == "listUsers" and users.group == "users"
    assert next(e for e in result if e.name == "GET /api/owners/{id}").group == "owners"


def test_commands_in_go_rust_java_and_python_packages():
    result = found(
        {
            "cmd/shop/main.go": ("go", "package main\n\nfunc main() {}\n"),
            "src/main.rs": ("rust", "fn main() {}\n"),
            "src/bin/tool.rs": ("rust", "fn main() {}\n"),
            "src/lib.rs": ("rust", "pub fn api() {}\n"),
            "demo/App.java": (
                "java",
                "package demo;\npublic class App {\n    public static void main(String[] args) {}\n}\n",
            ),
            "pkg/__main__.py": ("python", "print('run')\n"),
            "util.go": ("go", "package util\n\nfunc Helper() {}\n"),
        }
    )
    cli = {e.path: e for e in result if e.kind == "cli"}
    assert set(cli) == {
        "cmd/shop/main.go",
        "src/main.rs",
        "src/bin/tool.rs",
        "demo/App.java",
        "pkg/__main__.py",
    }
    assert cli["cmd/shop/main.go"].group == "shop"
    assert "src/lib.rs" not in cli and "util.go" not in cli


def test_consumers_schedules_and_event_handlers_from_decorators():
    result = found(
        {
            "tasks.py": (
                "python",
                "from celery import shared_task\n\n@shared_task\ndef send_email(to):\n    return to\n",
            ),
            "demo/Jobs.java": (
                "java",
                'package demo;\npublic class Jobs {\n    @Scheduled(cron = "0 0 * * *")\n    public void nightly() {}\n    @EventListener\n    public void onOrder(Object e) {}\n    @KafkaListener(topics = "t")\n    public void consume(String m) {}\n}\n',
            ),
        }
    )
    k = {(e.kind, e.handler) for e in result}
    assert ("worker", "tasks.send_email") in k
    assert ("scheduled", "demo.Jobs.nightly") in k
    assert ("event_handler", "demo.Jobs.onOrder") in k
    assert ("worker", "demo.Jobs.consume") in k


def test_next_js_pages_and_app_routes_become_ui_routes():
    result = found(
        {
            "pages/index.tsx": ("tsx", "export default function Home() { return null; }\n"),
            "pages/orders/index.tsx": (
                "tsx",
                "export default function Orders() { return null; }\n",
            ),
            "pages/orders/[id].tsx": ("tsx", "export default function Order() { return null; }\n"),
            "pages/api/hello.ts": ("typescript", "export default function h() {}\n"),
            "pages/_app.tsx": ("tsx", "export default function App() { return null; }\n"),
            "app/settings/page.tsx": ("tsx", "export default function S() { return null; }\n"),
        }
    )
    pages = {e.name for e in result if e.kind == "ui_route"}
    assert pages == {"page /", "page /orders", "page /orders/[id]", "page /settings"}


def test_a_library_with_no_other_entrypoint_exports_its_public_surface():
    result = found(
        {
            "src/lib.rs": ("rust", "pub fn parse() {}\npub struct Config;\nfn private() {}\n"),
            "src/util.rs": ("rust", "pub fn helper() {}\n"),
        }
    )
    assert {e.kind for e in result} == {"library_export"}
    assert {e.handler for e in result} == {"parse", "Config"}
    # with a command present, exports are not entrypoints
    with_cli = found(
        {"src/lib.rs": ("rust", "pub fn parse() {}\n"), "src/main.rs": ("rust", "fn main() {}\n")}
    )
    assert {e.kind for e in with_cli} == {"cli"}


def test_detection_is_deterministic_and_unique():
    files = {
        "a.go": (
            "go",
            'package main\nimport "github.com/gin-gonic/gin"\nfunc main() {\n\tr := gin.Default()\n\tr.GET("/x", h)\n\tr.GET("/x", h)\n}\nfunc h(c *gin.Context) {}\n',
        )
    }
    first = [(e.kind, e.key) for e in found(files)]
    assert first == [(e.kind, e.key) for e in found(files)]
    assert len(first) == len(set(first))
