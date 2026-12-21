"""What the agent may do without asking: the default policy.

The effective policy of a session will be the organisation's policy narrowed by the session's own
settings, and deny will win. This is the default every session starts from: reads run on their own,
every patch and every command waits for a person, publishing and network tools are not offered. A
person can approve a command once, or for the rest of the session with a rule (``exec: "pytest*"``).
Risk is a signal on the approval card; the decision comes from the class, the mode and the rules.
"""

import fnmatch
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Literal

Verdict = Literal["allow", "ask", "deny"]

#: With "Agent drives" on, these run without a prompt: they only test, check, build or preview.
TAKE_OVER_COMMANDS = (
    "run_tests *",  # the run_tests tool: the repository's own test runner, no free-form command
    "pytest*",
    "python -m pytest*",
    "python3 -m pytest*",
    "npm test*",
    "npm run test*",
    "npm run lint*",
    "npm run build*",
    "npm run typecheck*",
    "npx tsc*",
    "npx vitest*",
    "npx eslint*",
    "ruff check*",
    "ruff format*",
    "mypy*",
    "go test*",
    "cargo test*",
    "cargo check*",
    # Fixed tools, not commands the model writes: the session's static preview server (it only
    # serves public/) and its browser check, inside the session's sandbox. The full-stack preview
    # runs the server the agent wrote, so it still asks. The React build is also fixed: it runs only
    # in a throwaway container with no network, from the image's own config and no package scripts.
    "start_static_preview",
    "build_react_app",
    "session_browser_actions",
)
#: A command containing one of these is never run by the take-over list; it waits for a person.
#: (A rule the person approved themselves still applies.)
NEVER_AUTO_MARKERS = (
    "git push",
    "git remote",
    "rm -rf",
    "rm -fr",
    "sudo ",
    "curl ",
    "wget ",
    "| sh",
    "| bash",
    "chmod 777",
    "mkfs",
    "dd if=",
    "> /dev/",
    "ssh ",
    "scp ",
    "pip install",
    "npm install",
    "npm i ",
    "apt ",
)


@dataclass(frozen=True)
class Decision:
    verdict: Verdict
    reason: str = ""
    #: The rule that decided it, shown on the approval card.
    rule: str | None = None


def _plain_command(command: str) -> bool:
    """One simple command: no chaining, pipes, substitution or redirects, nothing never-auto."""
    lowered = f" {command.lower()} "
    if any(ch in command for ch in ";&|<>`$\n\r(){}"):
        return False
    return not any(marker in lowered for marker in NEVER_AUTO_MARKERS)


@dataclass(frozen=True)
class PolicyV1:
    #: An organisation may apply edits on its own: checkpoints make them reversible.
    auto_apply_edits: bool = False
    #: Patterns the person approved for this session, such as ``pytest*``.
    session_rules: tuple[str, ...] = ()
    #: "Agent drives": the person handed the session over. Edits and the test, check and build
    #: commands run on their own; everything dangerous still asks. Stop and checkpoints stay.
    take_over: bool = False

    def with_rules(self, rules: Iterable[str]) -> "PolicyV1":
        return PolicyV1(
            self.auto_apply_edits,
            tuple(dict.fromkeys([*self.session_rules, *rules])),
            self.take_over,
        )

    def with_take_over(self, enabled: bool) -> "PolicyV1":
        return PolicyV1(self.auto_apply_edits, self.session_rules, enabled)

    def decide(self, tool_class: str, rule_key: str, *, mode: str) -> Decision:
        if tool_class == "read":
            return Decision("allow", "reading changes nothing")
        if tool_class == "plan":
            if mode == "plan":
                return Decision("ask", "a plan needs the person's approval")
            return Decision("deny", "plans are proposed only in plan mode")
        if mode != "act":
            return Decision("deny", "this session is in plan mode and may only read")
        if tool_class == "edit":
            if self.auto_apply_edits or self.take_over:
                return Decision(
                    "allow",
                    "the person handed this session to the agent"
                    if self.take_over
                    else "the organisation applies edits automatically",
                    "edit: take over" if self.take_over else "edit: auto",
                )
            return Decision("ask", "an edit needs approval")
        if tool_class == "exec":
            for pattern in self.session_rules:
                if fnmatch.fnmatchcase(rule_key, pattern):
                    return Decision("allow", "approved earlier in this session", f"exec: {pattern}")
            if self.take_over and _plain_command(rule_key):
                for pattern in TAKE_OVER_COMMANDS:
                    if fnmatch.fnmatchcase(rule_key, pattern):
                        return Decision(
                            "allow", "a test, check or build command", f"exec: {pattern}"
                        )
            return Decision("ask", "a command needs approval")
        return Decision("deny", f"{tool_class} tools are not available")
