# ruff: noqa: E501
"""Call resolution from facts: the rules in order, with how each answer was reached (ADR 0013)."""

from app.analyzers.graph.build import FileEntry, resolve_imports
from app.analyzers.graph.call_resolution import ResolvedCall, resolve_calls

from tests.ast_facts.test_call_sites import facts_for


def project(files: dict[str, tuple[str, str]]) -> list[ResolvedCall]:
    entries = [
        FileEntry(f.file_id, path, language, f)
        for path, (language, source) in files.items()
        for f in [facts_for(path, language, source)]
    ]
    return resolve_calls(entries, resolve_imports(entries))


def one(
    calls: list[ResolvedCall], callee: str, receiver: str | None = ..., caller: str | None = ...
) -> ResolvedCall:  # type: ignore[assignment]
    found = [
        c
        for c in calls
        if c.callee == callee
        and (receiver is ... or c.receiver == receiver)
        and (caller is ... or c.caller == caller)
    ]
    assert len(found) == 1, (callee, [(c.callee, c.receiver, c.caller) for c in calls])
    return found[0]


GO = {
    "pkg/util/util.go": ("go", "package util\n\nfunc Tick() {}\n\nfunc hidden() {}\n"),
    "cmd/main.go": (
        "go",
        'package main\n\nimport (\n\t"fmt"\n\t"example.com/app/pkg/util"\n)\n\ntype Svc struct{}\n\nfunc (s *Svc) Run() { s.Stop() }\n\nfunc (s *Svc) Stop() {}\n\nfunc helper() {}\n\nfunc main() {\n\tutil.Tick()\n\thelper()\n\tfmt.Println("x")\n\t_ = len("abc")\n\tvar svc Svc\n\tsvc.Run()\n\tsvc.Missing()\n}\n',
    ),
}


def test_go_package_calls_same_file_builtins_and_external_packages():
    calls = project(GO)
    tick = one(calls, "Tick")
    assert tick.resolution == "resolved" and tick.basis == "derived"
    assert [(t.path, t.qualified_name) for t in tick.targets] == [
        ("pkg/util/util.go", "pkg.util.Tick")
    ]
    helper = one(calls, "helper")
    assert helper.resolution == "resolved" and helper.targets[0].path == "cmd/main.go"
    println = one(calls, "Println")
    assert println.resolution == "external" and println.external == "fmt"
    builtin = one(calls, "len")
    assert builtin.resolution == "external" and builtin.external == "builtin"


def test_go_method_calls_fall_back_to_the_method_name_and_say_so():
    calls = project(GO)
    run = one(calls, "Run")  # svc.Run(): a variable receiver, one method of that name
    assert run.resolution == "resolved" and run.basis == "inferred"
    stop = one(calls, "Stop", caller="cmd.Svc.Run")
    assert stop.resolution == "resolved" and stop.targets[0].qualified_name == "cmd.Svc.Stop"
    missing = one(calls, "Missing")
    assert missing.resolution == "unresolved" and missing.reason == "not_found"


JAVA = {
    "demo/Util.java": (
        "java",
        "package demo;\n\npublic class Util {\n    public static void log(String s) {}\n}\n",
    ),
    "demo/Repo.java": (
        "java",
        "package demo;\n\npublic class Repo {\n    public int findAll() { return 0; }\n}\n",
    ),
    "demo/Owner.java": (
        "java",
        'package demo;\n\npublic class Owner {\n    private final Repo repo = new Repo();\n\n    public int names() {\n        helper();\n        Util.log("x");\n        return repo.findAll();\n    }\n\n    private void helper() {}\n}\n',
    ),
}


def test_java_same_package_types_constructors_and_receivers():
    calls = project(JAVA)
    helper = one(calls, "helper")
    assert helper.resolution == "resolved" and helper.basis == "derived"
    log = one(calls, "log")
    assert (
        log.resolution == "resolved"
        and log.targets[0].qualified_name == "demo.Util.log"
        and log.basis == "derived"
    )
    repo = one(calls, "Repo", None)
    assert (
        repo.kind == "new"
        and repo.resolution == "resolved"
        and repo.targets[0].path == "demo/Repo.java"
    )
    find = one(calls, "findAll")
    assert find.resolution == "resolved" and find.basis == "inferred"


JS = {
    "lib/db.js": ("javascript", "function find(id) { return id; }\nmodule.exports = { find };\n"),
    "lib/a.js": ("javascript", "class A { run() { return 1; } }\nmodule.exports = { A };\n"),
    "lib/b.js": ("javascript", "class B { run() { return 2; } }\nmodule.exports = { B };\n"),
    "lib/svc.js": (
        "javascript",
        "const db = require('./db');\nconst { find: lookup } = require('./db');\nfunction load(id) {\n  lookup(id);\n  return db.find(id);\n}\nfunction go(x) { return x.run(); }\nmodule.exports = { load };\n",
    ),
}


def test_javascript_required_bindings_named_imports_and_ambiguity():
    calls = project(JS)
    via_binding = one(calls, "find", "db")
    assert via_binding.resolution == "resolved" and via_binding.basis == "derived"
    assert via_binding.targets[0].path == "lib/db.js"
    via_alias = one(calls, "lookup")  # `const { find: lookup } = require(...)` calls find in ./db
    assert via_alias.resolution == "resolved" and via_alias.targets[0].qualified_name.endswith(
        "find"
    )
    ambiguous = one(calls, "run", "x")
    assert ambiguous.resolution == "ambiguous" and ambiguous.basis == "inferred"
    assert {t.path for t in ambiguous.targets} == {"lib/a.js", "lib/b.js"}


RUST = {
    "src/util.rs": (
        "rust",
        "pub fn tick() {}\n\npub struct Config;\n\nimpl Config {\n    pub fn load() {}\n}\n",
    ),
    "src/lib.rs": (
        "rust",
        "mod util;\nuse crate::util;\n\npub fn run() {\n    util::tick();\n    util::Config::load();\n    helper();\n    Vec::new();\n}\n\nfn helper() {}\n",
    ),
}


def test_rust_module_paths_types_and_external_types():
    calls = project(RUST)
    helper = one(calls, "helper")
    assert helper.resolution == "resolved" and helper.targets[0].path == "src/lib.rs"
    tick = one(calls, "tick")
    assert tick.resolution == "resolved" and tick.targets[0].path == "src/util.rs"
    load = one(calls, "load")
    assert load.resolution in {"resolved", "ambiguous"} and any(
        t.path == "src/util.rs" for t in load.targets
    )
    new = one(calls, "new")  # Vec::new: not in the repository
    assert new.resolution == "unresolved" and new.reason == "not_found"


def test_a_name_with_too_many_candidates_is_unresolved_not_guessed():
    classes = "".join(f"class C{i} {{ ping() {{ return {i}; }} }}\n" for i in range(7))
    calls = project(
        {"lib/many.js": ("javascript", classes + "function f(x) { return x.ping(); }\n")}
    )
    ping = one(calls, "ping", "x")
    assert ping.resolution == "unresolved" and ping.reason == "too_many_candidates"


def test_resolution_is_deterministic():
    first = [(c.path, c.callee, c.resolution, c.targets) for c in project(GO)]
    second = [(c.path, c.callee, c.resolution, c.targets) for c in project(GO)]
    assert first == second
