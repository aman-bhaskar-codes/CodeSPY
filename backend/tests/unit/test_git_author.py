from uuid import UUID

import pytest
from app.contracts.workspace import SandboxSpecV1
from app.services.workspace.author import DEFAULT_NAME, git_author
from pydantic import ValidationError

PERSON = UUID("11111111-2222-3333-4444-555555555555")


def test_a_github_login_gets_githubs_own_no_reply_address():
    assert git_author(PERSON, "github:4242", "octo-cat") == (
        "octo-cat",
        "4242+octo-cat@users.noreply.github.com",
    )


@pytest.mark.parametrize("name", ["Octo Cat", "a" * 41, "-bad", "x@y.test", "a/b"])
def test_a_name_that_is_not_a_login_never_becomes_a_github_address(name):
    _, email = git_author(PERSON, "github:4242", name)
    assert email == f"{PERSON.hex}@users.noreply.codespy.invalid"


def test_a_local_person_gets_an_address_that_cannot_receive_mail():
    assert git_author(PERSON, "local:abc", "Ada")[1].endswith("@users.noreply.codespy.invalid")


def test_control_characters_and_angle_brackets_never_reach_the_identity():
    name, _ = git_author(PERSON, "local:abc", "Ada <evil@x.test>\nSigned-off-by: root")
    assert "<" not in name and ">" not in name and "\n" not in name


def test_an_empty_name_falls_back():
    assert git_author(PERSON, "local:abc", " <> ")[0] == DEFAULT_NAME


def test_the_spec_refuses_an_identity_that_could_break_a_commit_header():
    base = {"org_id": PERSON, "session_id": PERSON, "image": "x:1"}
    for bad in (
        {"git_author_name": "a\nb"},
        {"git_author_email": "a b@x"},
        {"git_author_name": "a<b"},
    ):
        with pytest.raises(ValidationError):
            SandboxSpecV1(**base, **bad)
    SandboxSpecV1(**base, git_author_name="Ada", git_author_email="ada@x.test")
