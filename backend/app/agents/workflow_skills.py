"""Select pinned, built-in instructions without changing tool authority."""

import re
from dataclasses import dataclass
from functools import lru_cache

from app.agents.prompts import PromptError, load_prompt

DIGESTS = {
    "trace-feature": "10a60885116b3243d4b044ab229c85dad426d63ba9d20c92ea100b4069901e3d",
    "build-starter": "4c408cb516b0662571099705810a411973884cc01fa8189581a7351ea29c2997",
    "fix-failing-test": "78b00539d19aae9d44fb0351aeeb5495b4555be84a50fe4cc7ecc8cf28e0a63a",
    "verify-ui": "5d7c21c98afb1035f23a6f053eed122601dc9cda7f693b84b8622987a08b7a9b",
    "add-fullstack-feature": "94f51cf8f9f498fb3110182e4c415b245c1e31560f52a1058e0fa37de1366308",
    "write-tests": "ea1728fbda8c46646c68751ffc77de913b9ee97575387c39e1a36af999c55b76",
    "research-and-cite": "a7ea7e3bf59c48addcc821757dd799c1427b6ee9c1d760ba985e91d5fd545a40",
    "review-changes": "decbe58e14b98f7fedb11bcf41ef6537363902240d0ba8f05d83bf77821b7d2c",
}

#: The revision a skill is read from; one not listed is at v1. Old versions stay on disk.
VERSIONS = {"trace-feature": "v2"}


@dataclass(frozen=True)
class Skill:
    """One bundled skill: its pinned text and what its front matter declares.

    ``tools`` can only narrow what a session offers; ``verify`` lists commands that show the work
    is done (the runner reports a result as unverified when they did not pass).
    """

    name: str
    description: str
    body: str
    tools: tuple[str, ...] = ()
    verify: tuple[str, ...] = ()


def _front_matter(text: str) -> tuple[dict[str, str | tuple[str, ...]], str]:
    parts = text.split("---", 2)
    if len(parts) < 3 or parts[0].strip():
        raise PromptError("a skill starts with front matter")
    fields: dict[str, str | tuple[str, ...]] = {}
    key = ""
    for line in parts[1].strip().splitlines():
        if line.startswith("  - ") and key:
            current = fields[key]
            fields[key] = (*(current if isinstance(current, tuple) else ()), line[4:].strip())
        elif ":" in line and not line.startswith(" "):
            key, _, value = line.partition(":")
            key = key.strip()
            fields[key] = value.strip() or ()
        else:
            raise PromptError(f"unreadable front matter line: {line[:40]!r}")
    return fields, parts[2].strip()


def _as_tuple(value: str | tuple[str, ...]) -> tuple[str, ...]:
    return value if isinstance(value, tuple) else ()


@lru_cache(maxsize=len(DIGESTS))
def load_skill_definition(name: str) -> Skill:
    if name not in DIGESTS:
        raise PromptError(f"unknown skill {name[:64]!r}")
    asset = load_prompt(name, VERSIONS.get(name, "v1"))
    if asset.digest != DIGESTS[name]:
        raise PromptError(f"bundled skill {name} differs from its pinned revision")
    fields, body = _front_matter(asset.text("SKILL.md"))
    if fields.get("name") != name or not isinstance(fields.get("description"), str):
        raise PromptError(f"skill {name} must declare its own name and a description")
    return Skill(
        name,
        str(fields["description"]),
        body,
        _as_tuple(fields.get("tools", ())),
        _as_tuple(fields.get("verify", ())),
    )


def load_workflow_skill(name: str) -> str:
    return load_skill_definition(name).body


def skill_catalogue() -> str:
    """The names and descriptions the model sees, so it can ask for a skill by name."""
    lines = [f"- {n}: {load_skill_definition(n).description}" for n in sorted(DIGESTS)]
    return "Skills you can load with load_skill:\n" + "\n".join(lines)


#: "Make me a portfolio", "I want a blog", "Create a notes app": a request for a whole new thing.
#: A change to something that exists ("Make the button blue") or a single file is not one.
_WANTS_A_NEW_THING = re.compile(
    r"(?:please\s+|can you\s+|could you\s+|i(?:'d| would)? (?:want|need|like) you to\s+)?"
    r"(?:(?:build|make|create|generate|scaffold|develop)\s+(?:me\s+)?"
    r"|set ?up\s+|i (?:want|need|would like)\s+)"
    r"(?:a|an|my|some|our)\s+"
    r"(?!(?:new\s+)?(?:file|function|test|tests|class|method|script|branch|commit|patch|variable|"
    r"component|folder|directory)\b)"
)


_REVIEW_REQUEST = re.compile(
    r"(?:(?:please|kindly)\s+|can you\s+|could you\s+)?"
    r"(?:review|audit|critique|proofread|code review|look over|go over|look through)\b"
)


def workflow_skill_name(
    workflow: str | None, user_text: str, *, browser_actions_available: bool = False
) -> str:
    if workflow == "reverse_engineer":
        if _REVIEW_REQUEST.match(user_text.strip().lower()):
            return "review-changes"
        return "trace-feature"
    if workflow == "preview_check" and browser_actions_available:
        return "verify-ui"
    if workflow == "improve":
        text = user_text.strip().lower()
        if re.match(r"build\b", text) or _WANTS_A_NEW_THING.match(text):
            return "build-starter"
        if re.search(r"\b(failing test|test failure|tests fail)\b", text):
            return "fix-failing-test"
    return ""


def workflow_skill(
    workflow: str | None, user_text: str, *, browser_actions_available: bool = False
) -> str:
    name = workflow_skill_name(
        workflow, user_text, browser_actions_available=browser_actions_available
    )
    return load_workflow_skill(name) if name else ""
