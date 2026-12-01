# ruff: noqa: E501
"""Log lines hold identifiers only: an exception is logged by type and place, never by its message (S-12)."""

import ast
from pathlib import Path

from app.logging_safe import describe

APP = Path(__file__).resolve().parents[2] / "app"
LEVELS = {"debug", "info", "warning", "warn", "error", "critical", "exception", "log"}
LOGGERS = {"logger", "log", "logging", "_logger"}


def offenders(source: str, file: str = "x.py") -> list[str]:
    tree = ast.parse(source)
    found: list[str] = []
    for handler in (n for n in ast.walk(tree) if isinstance(n, ast.ExceptHandler)):
        bound = handler.name
        for call in (c for stmt in handler.body for c in ast.walk(stmt) if isinstance(c, ast.Call)):
            f = call.func
            if not (
                isinstance(f, ast.Attribute)
                and f.attr in LEVELS
                and isinstance(f.value, ast.Name)
                and f.value.id in LOGGERS
            ):
                continue
            if f.attr == "exception" or any(k.arg == "exc_info" for k in call.keywords):
                found.append(f"{file}:{call.lineno} logs a traceback with the exception's message")
                continue
            safe = {
                id(a)
                for c in ast.walk(call)
                if isinstance(c, ast.Call)
                and isinstance(c.func, ast.Name)
                and c.func.id == "describe"
                for a in c.args
            }
            for name in (
                n
                for a in [*call.args, *[k.value for k in call.keywords]]
                for n in ast.walk(a)
                if isinstance(n, ast.Name)
            ):
                if bound and name.id == bound and id(name) not in safe:
                    found.append(f"{file}:{call.lineno} logs the exception {bound!r} itself")
    return found


def test_no_log_call_prints_an_exception_message_or_a_traceback():
    bad: list[str] = []
    for path in sorted(APP.rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        bad += offenders(path.read_text(), path.relative_to(APP.parent).as_posix())
    assert bad == [], "\n".join(bad)


def test_the_scan_sees_each_way_of_logging_an_exception():
    assert offenders("try:\n    pass\nexcept Exception as e:\n    logger.warning('x %s', e)\n")
    assert offenders("try:\n    pass\nexcept Exception as e:\n    logger.error(f'x {e}')\n")
    assert offenders("try:\n    pass\nexcept Exception:\n    logger.exception('x')\n")
    assert offenders("try:\n    pass\nexcept Exception:\n    logger.error('x', exc_info=True)\n")
    assert (
        offenders(
            "try:\n    pass\nexcept Exception as e:\n    logger.warning('x %s', describe(e))\n"
        )
        == []
    )
    assert (
        offenders(
            "try:\n    pass\nexcept Exception:\n    logger.warning('queue_ack_unavailable')\n"
        )
        == []
    )


def test_describe_names_the_type_and_the_place_and_never_the_message():
    try:
        int("secret-token-123")
    except ValueError as error:
        text = describe(error)
    assert text.startswith("ValueError") and "secret-token-123" not in text
    assert "test_log_content.py" in text or " at " in text
    assert describe(RuntimeError("never raised")) == "RuntimeError"
