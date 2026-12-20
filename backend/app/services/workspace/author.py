"""Who a session's Git commits are by: the signed-in person, taken from their principal record."""

import re
from uuid import UUID

_LOGIN = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$")
_UNSAFE = re.compile(r"[\x00-\x1f\x7f<>]")
DEFAULT_NAME = "CodeSPY user"


def git_author(principal_id: UUID, subject_key: str, display_name: str) -> tuple[str, str]:
    """The name and email for ``user.name`` and ``user.email``.

    A GitHub person with a plain login gets GitHub's own no-reply address, so the commit is
    attributed to them there; everyone else gets an address that can never receive mail.
    """
    name = _UNSAFE.sub("", display_name).strip()[:100] or DEFAULT_NAME
    kind, _, subject = subject_key.partition(":")
    if kind == "github" and subject.isdigit() and _LOGIN.fullmatch(display_name.strip()):
        return name, f"{subject}+{display_name.strip()}@users.noreply.github.com"
    return name, f"{principal_id.hex}@users.noreply.codespy.invalid"
