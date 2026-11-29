# ruff: noqa: E501
"""Every statement on a tenant table names its organisation, or has a written reason (SEC-0 finding S-9)."""

import tomllib
from pathlib import Path

from tests.security.tenant_scan import scan_app, scan_source, tenant_tables

ROOT = Path(__file__).resolve().parents[2]
REVIEWS = tomllib.loads(Path(__file__).with_name("tenant_reviews.toml").read_text())["review"]


def reviewed(finding):
    return any(r["file"] == finding.file and r["contains"] in finding.statement for r in REVIEWS)


def test_every_statement_on_a_tenant_table_names_an_organisation_or_is_reviewed():
    unreviewed = [f for f in scan_app(ROOT) if not reviewed(f)]
    assert unreviewed == [], "\n".join(
        f"{f.file}:{f.line} {f.tables}: {f.statement[:140]}" for f in unreviewed
    )


def test_every_review_still_matches_a_statement_and_says_why():
    found = scan_app(ROOT)
    for review in REVIEWS:
        assert len(review["verdict"]) >= 30, review
        assert any(f.file == review["file"] and review["contains"] in f.statement for f in found), (
            f"stale review: {review}"
        )


def test_the_scan_sees_a_statement_with_no_organisation_and_passes_one_with_it():
    tables = tenant_tables() | {"repositories"}
    bad = "from sqlalchemy import select\nasync def f(s, rid):\n    return await s.scalar(select(repositories.c.id).where(repositories.c.id == rid))\n"
    good = "from sqlalchemy import select\nasync def f(s, org, rid):\n    return await s.scalar(select(repositories.c.id).where(repositories.c.org_id == org, repositories.c.id == rid))\n"
    helper = "async def f(s, ref):\n    return await s.scalar(select(cpg_nodes.c.local_id).where(*scope_filter(cpg_nodes, ref)))\n"
    assert len(scan_source(bad, "x.py", tables)) == 1
    assert scan_source(good, "x.py", tables) == []
    assert scan_source(helper, "x.py", tables) == []
    assert (
        scan_source(
            "async def f(s):\n    return await s.scalar(select(unrelated.c.id))\n", "x.py", tables
        )
        == []
    )


def test_the_tenant_tables_are_the_ones_that_carry_an_organisation():
    names = tenant_tables()
    assert {"agent_sessions", "usage_events", "cpg_nodes", "source_files", "repositories"} <= names
    assert "organizations" not in names and "principals" not in names
