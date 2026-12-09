#!/usr/bin/env python3
"""One-off database setup for the hosted demo (RDS PostgreSQL 16). Run inside the VPC as an ECS task.

  prepare  as the RDS master user (named p2_admin): create roles, the database and extensions.
  grant    after `alembic upgrade head`: apply the application grants (phase2_db.grant_app).

Passwords arrive as environment variables injected from Secrets Manager; nothing is printed.
"""

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import phase2_db as base
from psycopg import sql

DATABASE = "codespy"
ROLES = {
    "p2_migration": "DB_MIGRATION_PASSWORD",
    "p2_api": "DB_API_PASSWORD",
    "p2_broker": "DB_BROKER_PASSWORD",
}


def values() -> dict[str, str]:
    return {
        "CODESPY_TEST_HOST": os.environ["DB_HOST"],
        "CODESPY_TEST_PORT": os.environ.get("DB_PORT", "5432"),
        "CODESPY_TEST_ADMIN_PASSWORD": os.environ["DB_ADMIN_PASSWORD"],
    }


def prepare(v: dict[str, str]) -> None:
    with base.connect(v) as c:
        for role, key in ROLES.items():
            password = sql.Literal(os.environ[key])
            if c.execute("SELECT 1 FROM pg_roles WHERE rolname=%s", (role,)).fetchone():
                c.execute(
                    sql.SQL("ALTER ROLE {} PASSWORD {}").format(
                        sql.Identifier(role), password
                    )
                )
            else:
                c.execute(
                    sql.SQL(
                        "CREATE ROLE {} LOGIN PASSWORD {} NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS"
                    ).format(sql.Identifier(role), password)
                )
        if not c.execute(
            "SELECT 1 FROM pg_roles WHERE rolname='codespy_app'"
        ).fetchone():
            c.execute(
                "CREATE ROLE codespy_app NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOBYPASSRLS"
            )
        # PostgreSQL 16: the master user needs INHERIT/SET on the owner role to grant on its tables.
        c.execute("GRANT p2_migration TO CURRENT_USER WITH INHERIT TRUE, SET TRUE")
        if not c.execute(
            "SELECT 1 FROM pg_database WHERE datname=%s", (DATABASE,)
        ).fetchone():
            c.execute(
                sql.SQL(
                    "CREATE DATABASE {} OWNER p2_migration TEMPLATE template0"
                ).format(sql.Identifier(DATABASE))
            )
    with base.connect(v, DATABASE) as c:
        for ext in ["uuid-ossp", "citext", "pg_trgm", "vector"]:
            c.execute(
                sql.SQL("CREATE EXTENSION IF NOT EXISTS {}").format(sql.Identifier(ext))
            )
        c.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
        c.execute("GRANT USAGE, CREATE ON SCHEMA public TO p2_migration")
        c.execute("GRANT USAGE ON SCHEMA public TO p2_api, p2_broker")
        found = {r[0] for r in c.execute("SELECT extname FROM pg_extension").fetchall()}
    print("prepared; extensions:", ",".join(sorted(found)))


def grant(v: dict[str, str]) -> None:
    base.grant_app(v, DATABASE)
    print("grants applied")


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in {"prepare", "grant"}:
        raise SystemExit("usage: hosted_db_setup.py prepare|grant")
    {"prepare": prepare, "grant": grant}[sys.argv[1]](values())
