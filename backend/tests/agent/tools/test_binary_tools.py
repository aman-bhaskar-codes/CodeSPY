"""The binary tools and the claim verifier work from published facts only (ADR 0017)."""

import json
from uuid import UUID

from app.analyzers.binary.extract import extract_binary_facts
from app.analyzers.binary.verify import BinaryClaimV1, verify_claim
from app.services.agent.tools import tools_for_mode
from app.services.agent.tools.base import ToolContext
from app.services.agent.tools.binary_tools import binary_tools

from tests.phase3.fixtures import binaries

ELF = UUID(int=1)
FACTS = extract_binary_facts(ELF, "bin/tool", binaries.elf64())
BY_ID = {str(ELF): FACTS}


class FakeBinary:
    def __init__(self, files):
        self._files = files

    async def files(self):
        return self._files

    async def bundles(self):
        return []


def ctx(files=(FACTS,)):
    return ToolContext(sandbox=None, handle=None, binary=FakeBinary(list(files)))  # type: ignore[arg-type]


async def run(name, files=(FACTS,), **args):
    tool = next(t for t in binary_tools() if t.name == name)
    parsed = tool.args_model.model_validate_json(json.dumps(args))
    return await tool.run(ctx(files), parsed)


async def test_files_and_sections_cite_byte_regions():
    listing = await run("binary_files")
    assert str(ELF) in listing.content and "elf/x86_64" in listing.content
    sections = await run("binary_sections", file_id=str(ELF))
    assert sections.status == "ok" and ".text" in sections.content
    kinds = {e.provenance.kind for e in sections.evidence if e.provenance}
    assert kinds == {"byte_range"}


async def test_strings_are_redacted_and_never_leak_the_secret():
    out = await run("binary_strings", file_id=str(ELF))
    assert "AKIA" not in out.content
    assert any(s.redacted for s in FACTS.strings)
    assert "redacted" in out.content
    assert any(s.redacted for s in FACTS.strings) == ("redacted" in out.content)


async def test_unknown_file_and_missing_service_are_refusals():
    bad = await run("binary_sections", file_id="nope")
    assert bad.status == "invalid" and bad.error_code == "unknown_file"
    tool = binary_tools()[0]
    none = await tool.run(ToolContext(sandbox=None, handle=None), tool.args_model())  # type: ignore[arg-type]
    assert none.error_code == "no_binary_facts"
    empty = await run("binary_files", files=())
    assert empty.error_code == "no_binary_facts"


async def test_tools_are_read_class_and_only_offered_when_asked():
    assert {t.tool_class for t in binary_tools()} == {"read"}
    base = {s.name for s in tools_for_mode("act").specs()}
    with_binary = {s.name for s in tools_for_mode("plan", binary=True).specs()}
    assert not any(n.startswith("binary_") for n in base)
    assert {t.name for t in binary_tools()} <= with_binary


def claim(**kw):
    return BinaryClaimV1(file_id=str(ELF), **kw)


def test_the_verifier_confirms_what_the_facts_show_and_refutes_fabrications():
    text = next(s for s in FACTS.sections if s.name == ".text")
    va = text.region.virtual_address
    ok = verify_claim(claim(kind="address_in_section", address=va, section=".text"), BY_ID)
    assert ok.verdict == "confirmed" and ok.region == text.region
    wrong = verify_claim(claim(kind="address_in_section", address=va, section=".data"), BY_ID)
    assert wrong.verdict == "refuted"
    nowhere = verify_claim(
        claim(kind="address_in_section", address=0xDEAD0000, section=".text"), BY_ID
    )
    assert nowhere.verdict == "refuted"
    ghost = verify_claim(BinaryClaimV1(kind="imports", file_id="x", name="f"), BY_ID)
    assert ghost.verdict == "refuted"


def test_instruction_claims_check_the_mnemonic_and_say_unknown_outside_windows():
    window = FACTS.disassembly[0]
    first = window.instructions[0]
    good = verify_claim(
        claim(kind="instruction_at", address=first.address, mnemonic=first.mnemonic), BY_ID
    )
    assert good.verdict == "confirmed"
    bad = verify_claim(
        claim(kind="instruction_at", address=first.address, mnemonic="hlt-not"), BY_ID
    )
    assert bad.verdict == "refuted"
    far = verify_claim(claim(kind="instruction_at", address=0x1, mnemonic="nop"), BY_ID)
    assert far.verdict == "unknown"


def test_symbols_imports_strings_and_incomplete_claims():
    assert verify_claim(claim(kind="imports", name="definitely_not_imported"), BY_ID).verdict in {
        "refuted",
        "unknown",
    }
    assert (
        verify_claim(claim(kind="symbol_at", name="main"), BY_ID).verdict == "unknown"
    )  # no address
    known = FACTS.strings[0].sha256
    assert verify_claim(claim(kind="string_sha256", sha256=known), BY_ID).verdict == "confirmed"
    absent = verify_claim(claim(kind="string_sha256", sha256="0" * 64), BY_ID)
    assert absent.verdict == "unknown"
