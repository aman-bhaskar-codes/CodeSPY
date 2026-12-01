"""Call sites in per-file facts: Go, Java, Rust and JavaScript, with their callers (ADR 0013)."""

from hashlib import sha256
from uuid import uuid4

import pytest
from app.analyzers.facts import extract_facts
from app.contracts.ast_facts import FileFactsV1
from app.contracts.structure import AnalysisBudget, SourceUnitV1
from app.domain.canonical_json import semantic_digest


def facts_for(path: str, language: str, source: str) -> FileFactsV1:
    data = source.encode()
    unit = SourceUnitV1(
        file_id=uuid4(), path=path, sha256=sha256(data).hexdigest(), data=data, language=language
    )
    return extract_facts(unit, AnalysisBudget(wall_seconds=60.0, max_syntax_nodes=10**7))


def seen(facts: FileFactsV1) -> set[tuple[str | None, str, str | None, str]]:
    return {(c.caller, c.callee, c.receiver, c.kind) for c in facts.calls}


GO = """package app

import "fmt"

type Server struct{}

func helper(x int) int { return x }

func (s *Server) Run() {
	fmt.Println("hi")
	helper(1)
	s.Stop()
	go func() { helper(2) }()
}

func (s *Server) Stop() {}

var started = helper(0)
"""


def test_go_calls_with_receivers_and_callers():
    facts = facts_for("app/server.go", "go", GO)
    assert ("app.Server.Run", "Println", "fmt", "call") in seen(facts)
    assert ("app.Server.Run", "helper", None, "call") in seen(facts)
    assert ("app.Server.Run", "Stop", "s", "call") in seen(facts)
    # the call inside a function literal belongs to the method that holds it
    assert sum(1 for c in facts.calls if c.callee == "helper" and c.caller == "app.Server.Run") == 2
    assert (None, "helper", None, "call") in seen(
        facts
    )  # a package-level initialiser has no caller
    assert next(c for c in facts.calls if c.callee == "Println").arguments == 1


JAVA = """package demo;

import java.util.List;

public class Owner {
    private final Repo repo = new Repo();

    public List<String> names() {
        helper();
        return repo.findAll();
    }

    private void helper() {
        Util.log("x");
    }
}
"""


def test_java_calls_and_constructions():
    facts = facts_for("demo/Owner.java", "java", JAVA)
    s = seen(facts)
    assert ("demo.Owner.names", "helper", None, "call") in s
    assert ("demo.Owner.names", "findAll", "repo", "call") in s
    assert ("demo.Owner.helper", "log", "Util", "call") in s
    assert (None, "Repo", None, "new") in s  # a field initialiser is not inside a method


RUST = """use std::fmt;

pub fn run() {
    helper();
    Config::load();
    let v = Vec::new();
    v.push(1);
    util::tick(2);
}

fn helper() {}
"""


def test_rust_calls_paths_and_methods():
    facts = facts_for("src/lib.rs", "rust", RUST)
    s = seen(facts)
    assert any(c[1] == "helper" and c[2] is None for c in s)
    assert any(c[1] == "load" and c[2] == "Config" for c in s)
    assert any(c[1] == "new" and c[2] == "Vec" for c in s)
    assert any(c[1] == "push" and c[2] == "v" for c in s)
    assert any(c[1] == "tick" and c[2] == "util" for c in s)


JS = """const db = require('./db');
function load(id) {
  return db.find(id);
}
class Service {
  run() { load(1); return new Helper(); }
}
module.exports = { load };
"""


def test_javascript_calls_and_constructions():
    facts = facts_for("lib/svc.js", "javascript", JS)
    s = seen(facts)
    assert any(c[1] == "require" for c in s)
    assert any(c[0] and c[0].endswith("load") and c[1] == "find" and c[2] == "db" for c in s)
    assert any(c[1] == "Helper" and c[3] == "new" for c in s)


def test_a_file_without_calls_keeps_its_old_digest_and_one_with_calls_has_its_own():
    quiet = facts_for("a.go", "go", "package a\n\nfunc F() {}\n")
    assert quiet.calls == ()
    legacy = quiet.model_dump(mode="json")
    legacy.pop("manifest")
    legacy.pop("calls")
    assert quiet.facts_sha256() == semantic_digest(legacy)
    loud = facts_for("a.go", "go", "package a\n\nfunc F() { G() }\nfunc G() {}\n")
    assert loud.calls and loud.facts_sha256() != quiet.facts_sha256()


def test_the_per_file_call_cap_marks_the_file_truncated():
    body = "package a\n\nfunc F() {\n" + "\tG()\n" * 2100 + "}\n\nfunc G() {}\n"
    facts = facts_for("a.go", "go", body)
    assert len(facts.calls) == 2000
    assert any(d.code == "fact_capacity" for d in facts.diagnostics)


@pytest.mark.parametrize("language", ["go", "java", "rust", "javascript"])
def test_unparseable_input_does_not_crash_call_extraction(language):
    facts = facts_for("x.txt", language, "((( ))) call( \x00 {{{ fn )")
    assert facts.status == "partial"
