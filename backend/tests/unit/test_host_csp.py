"""The policies the host's web server sends are the ones the browser tests enforce."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
CADDYFILE = (ROOT / "infra" / "hosted-single" / "Caddyfile").read_text()


def enforced_by(spec: str, name: str) -> str:
    source = (ROOT / "frontend" / "tests" / spec).read_text()
    array = re.search(rf"{name} = \[(.*?)\]\.join", source, re.S)
    assert array, f"{spec} has no {name}"
    return "; ".join(re.findall(r'"(.*?)",?\n', array.group(1) + "\n"))


def sent(path_matcher: str) -> str:
    block = re.search(
        rf"{path_matcher}\s*\{{\s*header Content-Security-Policy \"(.*?)\"", CADDYFILE, re.S
    )
    assert block, f"the Caddyfile sets no policy for {path_matcher}"
    return block.group(1)


def test_workbench_policy_is_the_enforced_one() -> None:
    assert sent("handle /vscode.html") == enforced_by(
        "vscode/connected/workbench-csp.spec.ts", "WORKBENCH_POLICY"
    )


def test_classic_shell_policy_is_the_enforced_one() -> None:
    assert sent("handle") == enforced_by("csp/csp.spec.ts", "POLICY")
