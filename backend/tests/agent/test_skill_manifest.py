"""Skills are pinned instructions: they load by name, declare their own, and grant nothing."""

import pytest
from app.agents.prompts import PromptError
from app.agents.workflow_skills import (
    DIGESTS,
    _front_matter,
    load_skill_definition,
    skill_catalogue,
)
from app.services.agent.tools.skill_tools import LoadSkill, LoadSkillArgs


@pytest.mark.parametrize("name", sorted(DIGESTS))
def test_every_bundled_skill_loads_and_names_itself(name):
    skill = load_skill_definition(name)
    assert skill.name == name and skill.description and skill.body


def test_the_catalogue_lists_every_skill():
    text = skill_catalogue()
    assert all(f"- {name}:" in text for name in DIGESTS)


def test_front_matter_reads_lists_and_refuses_junk():
    fields, body = _front_matter(
        "---\nname: x\ndescription: d\ntools:\n  - read_file\n  - grep\n"
        "verify:\n  - pytest -q\n---\nBody"
    )
    assert fields["tools"] == ("read_file", "grep") and fields["verify"] == ("pytest -q",)
    assert body == "Body"
    with pytest.raises(PromptError):
        _front_matter("no front matter")
    with pytest.raises(PromptError):
        _front_matter("---\n  stray indented line\n---\nx")


def test_an_unknown_skill_is_not_loadable():
    with pytest.raises(PromptError):
        load_skill_definition("../../etc/passwd")


async def test_load_skill_returns_the_pinned_text_and_refuses_unknown_names():
    tool = LoadSkill()
    ok = await tool.run(None, LoadSkillArgs(name="build-starter"))  # type: ignore[arg-type]
    assert ok.status == "ok" and "minimum files" in ok.content
    bad = await tool.run(None, LoadSkillArgs(name="nope"))  # type: ignore[arg-type]
    assert bad.error_code == "unknown_skill"
