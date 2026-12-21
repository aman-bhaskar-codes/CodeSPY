"""Destination allowlist checked before opening any test database connection."""

import re

CONNECTED_PROJECT = "codespy-connected-tests"
CONNECTED_PORT = 56433


def validate_target(*, host: str, port: int, database: str, marker: str, project: str) -> None:
    if host not in {"127.0.0.1", "localhost", "::1"}:
        raise ValueError("test PostgreSQL must use a loopback host")
    if project not in {"codespy-phase2-tests", CONNECTED_PROJECT} or not re.fullmatch(
        r"[0-9a-f]{32}", marker
    ):
        raise ValueError("disposable ownership marker required")
    expected_port = CONNECTED_PORT if project == CONNECTED_PROJECT else 55433
    if port != expected_port:
        raise ValueError(f"test PostgreSQL must use loopback port {expected_port}")
    if not re.fullmatch(r"codespy_p2_test_[a-z0-9_]{1,60}", database):
        raise ValueError("test database name rejected")
