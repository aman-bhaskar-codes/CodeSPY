# ruff: noqa: E501
"""Finds database statements on tenant tables that name no organisation (SEC-0 finding S-9).

Every ``select``, ``update`` and ``delete`` on a table that has an ``org_id`` column must say which organisation it is
for: its statement mentions ``org_id`` or one of the shared scope helpers. A statement that does not is not
necessarily wrong (a retention purge works across organisations on purpose), so each one found is reviewed once, with
a written verdict, in ``tenant_reviews.toml``; a new one fails the test until it is reviewed.

This is a pattern check over the source, not a proof: it cannot see a statement built through a helper that hides the
table, and a statement that mentions ``org_id`` in a way that does not filter on it passes.
"""

import ast
import importlib
import pkgutil
import re
from dataclasses import dataclass
from pathlib import Path

import sqlalchemy as sa

KINDS = {"select", "update", "delete"}
SCOPE_WORDS = re.compile(r"org_id|scope_filter|_scope\(|ref\.org")


@dataclass(frozen=True)
class Finding:
    file: str
    line: int
    tables: tuple[str, ...]
    statement: str


def tenant_tables() -> set[str]:
    import app.models as models
    from app.models.phase2_tables import PHASE2_TABLES

    names: set[str] = set()
    for module in pkgutil.iter_modules(models.__path__):
        loaded = importlib.import_module(f"app.models.{module.name}")
        for name, value in vars(loaded).items():
            if isinstance(value, sa.Table) and "org_id" in value.c:
                names.add(name)
    names.update(k for k, v in PHASE2_TABLES.items() if "org_id" in v.c)
    return names


def scan_source(source: str, file: str, tables: set[str]) -> list[Finding]:
    tree = ast.parse(source)
    parents: dict[ast.AST, ast.AST] = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            parents[child] = node
    found: list[Finding] = []
    for node in ast.walk(tree):
        if not (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id in KINDS
            and node.args
        ):
            continue
        text = ast.get_source_segment(source, node.args[0]) or ""
        names = set(
            re.findall(r"[A-Za-z_][A-Za-z0-9_]*", text.split(".c.")[0] if ".c." in text else text)
        )
        names |= set(re.findall(r'PHASE2_TABLES\["(\w+)"\]', text))
        hit = names & tables
        if not hit:
            continue
        statement: ast.AST = node
        while statement in parents and not isinstance(statement, ast.stmt):
            statement = parents[statement]
        segment = ast.get_source_segment(source, statement) or ""
        if not SCOPE_WORDS.search(segment):
            found.append(Finding(file, node.lineno, tuple(sorted(hit)), " ".join(segment.split())))
    return found


def scan_app(root: Path) -> list[Finding]:
    tables = tenant_tables()
    found: list[Finding] = []
    for path in sorted((root / "app").rglob("*.py")):
        parts = path.relative_to(root).parts
        if "models" in parts or "__pycache__" in parts:
            continue
        found += scan_source(path.read_text(), path.relative_to(root).as_posix(), tables)
    return found
