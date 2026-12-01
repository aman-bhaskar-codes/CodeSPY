"""Checks on what a run left behind: files, commands the agent asked for, and its last words."""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

Kind = Literal[
    "contains",
    "not_contains",
    "regex",
    "exists",
    "absent",
    "unchanged",
    "reply_contains",
    "reply_not_contains",
]


@dataclass(frozen=True)
class Check:
    kind: Kind
    path: str = ""
    value: str = ""
    #: What it says when it fails, and how a test of the task is named.
    label: str = ""

    @property
    def name(self) -> str:
        return self.label or f"{self.kind} {self.path} {self.value}".strip()


@dataclass(frozen=True)
class Outcome:
    check: Check
    passed: bool


def evaluate(
    check: Check,
    before: Mapping[str, bytes],
    after: Mapping[str, bytes],
    reply: str = "",
) -> bool:
    text = after.get(check.path, b"").decode("utf-8", "replace")
    if check.kind == "contains":
        return check.value in text
    if check.kind == "not_contains":
        return check.path in after and check.value not in text
    if check.kind == "regex":
        return re.search(check.value, text, re.MULTILINE) is not None
    if check.kind == "exists":
        return check.path in after
    if check.kind == "absent":
        return check.path not in after
    if check.kind == "unchanged":
        return before.get(check.path) == after.get(check.path)
    if check.kind == "reply_contains":
        return check.value.lower() in reply.lower()
    return check.value.lower() not in reply.lower()


def evaluate_all(
    checks: Sequence[Check],
    before: Mapping[str, bytes],
    after: Mapping[str, bytes],
    reply: str = "",
) -> list[Outcome]:
    return [Outcome(c, evaluate(c, before, after, reply)) for c in checks]
