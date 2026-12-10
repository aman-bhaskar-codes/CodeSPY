"""Checks a model's claims about a binary against the published facts (ADR 0017).

A claim names a file and one thing the model says is true: an address lies in a section, a symbol
sits at an address, an instruction is at an address, an import or a string exists. The verdict is
``confirmed`` only when the facts show it, ``refuted`` when they show otherwise, and ``unknown``
when the facts do not cover it (a partial file, a window that was not disassembled). Nothing here
reads the sample; it is a pure function of the facts.
"""

from typing import Annotated, Literal

from app.contracts.binary_facts import BinaryFileFactsV1, ByteRegionV1
from app.contracts.bundle_facts import BundleFactsV1
from app.domain.scope import Contract
from pydantic import Field

Verdict = Literal["confirmed", "refuted", "unknown"]
Addr = Annotated[int, Field(ge=0, le=2**64 - 1)]


class BinaryClaimV1(Contract):
    kind: Literal["address_in_section", "symbol_at", "instruction_at", "imports", "string_sha256"]
    file_id: str
    address: Addr | None = None
    section: str | None = Field(default=None, max_length=64)
    name: str | None = Field(default=None, max_length=512)
    mnemonic: str | None = Field(default=None, max_length=32)
    sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")


class BinaryVerdictV1(Contract):
    verdict: Verdict
    reason: str = Field(max_length=256)
    region: ByteRegionV1 | None = None


def _need(claim: BinaryClaimV1, *fields: str) -> BinaryVerdictV1 | None:
    missing = [f for f in fields if getattr(claim, f) is None]
    if missing:
        return BinaryVerdictV1(verdict="unknown", reason=f"the claim lacks {', '.join(missing)}")
    return None


def _in_section(facts: BinaryFileFactsV1, address: int) -> tuple[int, str] | None:
    for index, s in enumerate(facts.sections):
        base = s.region.virtual_address
        if base is not None and base <= address < base + max(s.virtual_size, s.region.length, 1):
            return index, s.name
    return None


def verify_claim(claim: BinaryClaimV1, files: dict[str, BinaryFileFactsV1]) -> BinaryVerdictV1:
    facts = files.get(claim.file_id)
    if facts is None:
        return BinaryVerdictV1(verdict="refuted", reason="there is no such file in this snapshot")
    partial = facts.status == "partial"
    if claim.kind == "address_in_section":
        if (bad := _need(claim, "address", "section")) is not None:
            return bad
        assert claim.address is not None
        found = _in_section(facts, claim.address)
        if found is not None and found[1] == claim.section:
            return BinaryVerdictV1(
                verdict="confirmed",
                reason=f"the address lies in section {found[1]}",
                region=facts.sections[found[0]].region,
            )
        if found is not None:
            return BinaryVerdictV1(
                verdict="refuted", reason=f"the address lies in section {found[1]}, not that one"
            )
        return BinaryVerdictV1(
            verdict="unknown" if partial else "refuted",
            reason="the address lies in no known section",
        )
    if claim.kind == "symbol_at":
        if (bad := _need(claim, "address", "name")) is not None:
            return bad
        named = [s for s in facts.symbols if s.name == claim.name]
        for s in named:
            if s.address == claim.address:
                return BinaryVerdictV1(
                    verdict="confirmed",
                    reason="a symbol with that name is at that address",
                    region=s.region,
                )
        if named:
            return BinaryVerdictV1(
                verdict="refuted", reason="the symbol exists but at another address"
            )
        return BinaryVerdictV1(
            verdict="unknown" if partial or not facts.symbols else "refuted",
            reason="no symbol with that name"
            if facts.symbols
            else "the file has no symbols (stripped), so this cannot be checked",
        )
    if claim.kind == "instruction_at":
        if (bad := _need(claim, "address", "mnemonic")) is not None:
            return bad
        for window in facts.disassembly:
            for ins in window.instructions:
                if ins.address == claim.address:
                    ok = ins.mnemonic == claim.mnemonic
                    return BinaryVerdictV1(
                        verdict="confirmed" if ok else "refuted",
                        reason="the instruction there is " + ins.mnemonic,
                        region=window.region if ok else None,
                    )
        return BinaryVerdictV1(
            verdict="unknown", reason="that address is outside the disassembled windows"
        )
    if claim.kind == "imports":
        if (bad := _need(claim, "name")) is not None:
            return bad
        for imp in facts.imports:
            if imp.name == claim.name:
                return BinaryVerdictV1(
                    verdict="confirmed", reason="the import table names it", region=imp.region
                )
        return BinaryVerdictV1(
            verdict="unknown" if partial else "refuted", reason="the import table does not name it"
        )
    if (bad := _need(claim, "sha256")) is not None:
        return bad
    for st in facts.strings:
        if st.sha256 == claim.sha256:
            return BinaryVerdictV1(
                verdict="confirmed",
                reason="a string with that hash is in the file",
                region=st.region,
            )
    return BinaryVerdictV1(
        verdict="unknown",
        reason="the string list is capped, so absence proves nothing"
        if len(facts.strings) >= 1000
        else "no string with that hash was extracted",
    )


class BundleClaimV1(Contract):
    kind: Literal["host", "capability", "source", "bundler"]
    file_id: str
    value: str = Field(min_length=1, max_length=512)


def verify_bundle_claim(claim: BundleClaimV1, bundles: dict[str, BundleFactsV1]) -> BinaryVerdictV1:
    """A claim about a bundle is confirmed by its facts; absence is unknown when a list was capped
    or the map was not read, and refuted otherwise."""
    b = bundles.get(claim.file_id)
    if b is None:
        return BinaryVerdictV1(verdict="refuted", reason="there is no such bundle in this snapshot")
    value = claim.value
    if claim.kind == "bundler":
        if b.bundler == "unknown":
            return BinaryVerdictV1(verdict="unknown", reason="no bundler signature matched")
        ok = b.bundler == value
        return BinaryVerdictV1(
            verdict="confirmed" if ok else "refuted",
            reason=f"the bundler signature is {b.bundler}",
            region=b.bundler_region if ok else None,
        )
    if claim.kind == "host":
        for h in b.hosts:
            if h.host == value.lower():
                return BinaryVerdictV1(
                    verdict="confirmed", reason="the bundle names that host", region=h.region
                )
        return BinaryVerdictV1(
            verdict="unknown" if b.truncated else "refuted",
            reason="the host list was capped" if b.truncated else "the bundle does not name it",
        )
    if claim.kind == "capability":
        for c in b.capabilities:
            if c.name == value:
                return BinaryVerdictV1(
                    verdict="confirmed",
                    reason=f"{c.count} token(s) associated with it (a hint, not proof)",
                    region=c.region,
                )
        return BinaryVerdictV1(verdict="refuted", reason="no token associated with it was found")
    if value in b.source_map.sources:
        return BinaryVerdictV1(
            verdict="confirmed", reason="the inline source map lists it", region=b.source_map.region
        )
    if b.source_map.kind != "inline":
        return BinaryVerdictV1(
            verdict="unknown", reason="the source map is absent or external, so sources are unknown"
        )
    return BinaryVerdictV1(
        verdict="unknown" if len(b.source_map.sources) >= 2000 else "refuted",
        reason="the inline source map does not list it",
    )
