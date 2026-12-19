"""Select pinned, built-in instructions without changing tool authority."""

import re
from functools import lru_cache

from app.agents.prompts import PromptError, load_prompt

DIGESTS = {
    "trace-feature": "7799cabc6c485f65d93871a6b56d62e019fba2af3d6443f952a4b0edd9833a1f",
    "build-starter": "4c408cb516b0662571099705810a411973884cc01fa8189581a7351ea29c2997",
    "fix-failing-test": "78b00539d19aae9d44fb0351aeeb5495b4555be84a50fe4cc7ecc8cf28e0a63a",
    "verify-ui": "5d7c21c98afb1035f23a6f053eed122601dc9cda7f693b84b8622987a08b7a9b",
}


@lru_cache(maxsize=len(DIGESTS))
def load_workflow_skill(name: str) -> str:
    asset = load_prompt(name, "v1")
    if asset.digest != DIGESTS[name]:
        raise PromptError(f"bundled skill {name} differs from its pinned revision")
    return asset.text("SKILL.md").split("---", 2)[2].strip()


def workflow_skill_name(
    workflow: str | None, user_text: str, *, browser_actions_available: bool = False
) -> str:
    if workflow == "reverse_engineer":
        return "trace-feature"
    if workflow == "preview_check" and browser_actions_available:
        return "verify-ui"
    if workflow == "improve":
        text = user_text.strip().lower()
        if re.match(r"build\b", text):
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
