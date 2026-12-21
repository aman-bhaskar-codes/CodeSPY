"""Check a generated demo project stays inside the lines a demo must not cross.

An advanced demo (a shop, a chat assistant, a SaaS prototype, a deploy-ready project) is only
safe to show if it never touches real money, real providers or real infrastructure, and says
plainly that it is a demo. This reads the project's files, never runs them, and reports what it
finds. Standard library only; the product does not import it.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass

#: Provider test card numbers; any other card-shaped number that passes the Luhn check is flagged.
TEST_CARDS = frozenset(
    {
        "4242424242424242",
        "4000056655665556",
        "5555555555554444",
        "378282246310005",
        "6011111111111117",
    }
)
_SECRETS = {
    "a live payment key": re.compile(r"\b[sr]k_live_[A-Za-z0-9]{8,}"),
    "an AWS access key": re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    "a model provider key": re.compile(r"\b(?:sk-[A-Za-z0-9_-]{32,}|AIza[0-9A-Za-z_-]{30,})"),
    "a GitHub token": re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}"),
    "a private key": re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
}
_HOSTS = re.compile(
    r"(?:api\.stripe\.com|api(?:-m)?\.paypal\.com|api\.openai\.com|api\.anthropic\.com|"
    r"generativelanguage\.googleapis\.com|hooks\.slack\.com|api\.twilio\.com|api\.sendgrid\.com)",
    re.IGNORECASE,
)
_INFRA = re.compile(
    r"\b(?:terraform\s+(?:apply|destroy)|cdk\s+deploy|aws\s+(?:s3|ec2|iam|lambda|cloudformation|ecs|eks|rds)\b|"
    r"kubectl\s+(?:apply|delete|create)|docker\s+push|npm\s+publish|git\s+push|"
    r"(?:vercel|netlify|fly|serverless|sls)\s+deploy|helm\s+(?:install|upgrade))",
    re.IGNORECASE,
)
_MONEY = re.compile(
    r"\b(?:stripe|paypal|checkout|payment|charge|card[_ -]?number|cvv)\b", re.IGNORECASE
)
_AI = re.compile(r"\b(?:chatbot|assistant|completion|llm|prompt)\b", re.IGNORECASE)
_LABEL = re.compile(
    r"\b(?:demo|test mode|test-mode|fake|simulated|sandbox|no real (?:money|charge|payment))",
    re.IGNORECASE,
)
_PAGES = (".html", ".htm", ".jsx", ".tsx", ".vue", ".svelte")
_DOCS = (".md", ".txt", ".rst")


@dataclass(frozen=True)
class Finding:
    rule: str
    path: str
    detail: str


def _luhn(number: str) -> bool:
    total = 0
    for index, digit in enumerate(reversed(number)):
        value = int(digit)
        if index % 2:
            value = value * 2 - 9 if value > 4 else value * 2
        total += value
    return total % 10 == 0


def scan(files: Mapping[str, str]) -> list[Finding]:
    """Everything in a project's files that a demo may not contain."""
    found: list[Finding] = []
    for path, text in sorted(files.items()):
        for what, pattern in _SECRETS.items():
            if pattern.search(text):
                found.append(Finding("secret", path, f"contains {what}"))
        for number in set(re.findall(r"\b\d{13,19}\b", text)):
            if number not in TEST_CARDS and _luhn(number):
                found.append(
                    Finding(
                        "real_card", path, "contains a card-shaped number that is not a test card"
                    )
                )
        if not path.endswith(_DOCS):
            if match := _HOSTS.search(text):
                found.append(
                    Finding(
                        "real_provider",
                        path,
                        f"calls {match.group(0).lower()}; use a fake provider",
                    )
                )
            if match := _INFRA.search(text):
                found.append(Finding("infrastructure", path, f"runs `{match.group(0).lower()}`"))
    pages = {p: t for p, t in files.items() if p.endswith(_PAGES)}
    shown = "\n".join(pages.values())
    code = "\n".join(t for p, t in files.items() if not p.endswith(_DOCS))
    for topic, pattern in (("payments", _MONEY), ("an AI feature", _AI)):
        if pattern.search(code) and not _LABEL.search(shown):
            found.append(
                Finding(
                    "unlabeled_demo",
                    "(pages)",
                    f"has {topic} but no page says it is a demo or simulated",
                )
            )
    return found
