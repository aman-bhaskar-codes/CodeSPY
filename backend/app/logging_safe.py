# ruff: noqa: E501
"""Describe an exception for a log line without its message.

An exception's message can carry what the code was handling: file content, a model's arguments, a person's input (a
validation error quotes the value it refused, a database error quotes its parameters). A log line must hold
identifiers only, so it names the exception's type and where it was raised, never its text.
"""

import traceback


def describe(error: BaseException) -> str:
    """``ValueError at app/services/x.py:123 in function`` (the innermost frame), with no message."""
    frames = traceback.extract_tb(error.__traceback__)
    where = (
        f" at {frames[-1].filename.rsplit('/app/', 1)[-1]}:{frames[-1].lineno} in {frames[-1].name}"
        if frames
        else ""
    )
    return f"{type(error).__name__}{where}"
