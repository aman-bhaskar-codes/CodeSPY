"""The agent working on a real admitted snapshot instead of the demo files."""

import hashlib
import os

import pytest
from app.adapters.model.scripted import ScriptedTurn
from app.adapters.sandbox.fake import FakeSandbox
from app.contracts.workspace import SnapshotRefV1
from app.ports.source_reader import AdmittedSourceReadV1, SourceReaderPort, SourceReaderUnavailable
from app.services.agent.snapshot_files import AdmittedBaseFiles, AdmittedSnapshotFiles

from tests.agent.journey.support import build_world, call

pytestmark = pytest.mark.skipif(
    os.environ.get("CODESPY_TEST_SCHEMA_TARGET") != "head",
    reason="requires the current schema head",
)

CONTENT = b"print(1)\n"  # the one file of the admitted fixture archive: a.py


class Reader(SourceReaderPort):
    def __init__(self, files):
        self.files, self.asked = files, []

    async def read(self, request: AdmittedSourceReadV1) -> bytes:
        self.asked.append(request.path)
        return self.files[request.path]


async def ref_of(world):
    return SnapshotRefV1(
        org_id=world.ctx.org_id,
        repository_id=world.session.repository_id,
        snapshot_id=world.session.snapshot_id,
    )


async def plain_world(factory, tmp_path):
    return await build_world(factory, tmp_path, [], mode="act")


async def test_the_files_of_the_snapshot_come_back_verified(factory, tmp_path):
    world = await plain_world(factory, tmp_path)
    reader = Reader({"a.py": CONTENT})
    files = AdmittedSnapshotFiles(factory, reader)
    got = [item async for item in files.files(await ref_of(world))]
    assert got == [("a.py", CONTENT)] and reader.asked == ["a.py"]


async def test_bytes_that_do_not_match_what_was_admitted_are_refused(factory, tmp_path):
    world = await plain_world(factory, tmp_path)
    files = AdmittedSnapshotFiles(factory, Reader({"a.py": b"print(2)\n"}))
    with pytest.raises(SourceReaderUnavailable):
        _ = [item async for item in files.files(await ref_of(world))]


async def test_another_organisations_snapshot_is_not_readable(factory, tmp_path):
    world = await plain_world(factory, tmp_path)
    other = await build_world(factory, tmp_path / "other", [], mode="act")
    ref = (await ref_of(world)).model_copy(update={"org_id": other.ctx.org_id})
    with pytest.raises(Exception):  # noqa: B017 -- any refusal will do: the snapshot is not theirs to read
        _ = [
            item
            async for item in AdmittedSnapshotFiles(factory, Reader({"a.py": CONTENT})).files(ref)
        ]


async def test_the_base_files_port_gives_hashes_and_bytes(factory, tmp_path):
    world = await plain_world(factory, tmp_path)
    base = AdmittedBaseFiles(factory, Reader({"a.py": CONTENT}), await ref_of(world))
    assert dict(await base.hashes()) == {"a.py": hashlib.sha256(CONTENT).hexdigest()}
    assert await base.read("a.py") == CONTENT and await base.read("missing.py") is None


async def test_a_session_reads_the_real_file_through_the_loop(factory, tmp_path):
    reader = Reader({"a.py": CONTENT})
    world = await build_world(
        factory,
        tmp_path,
        [
            ScriptedTurn(tool_calls=[call("c1", "read_file", path="a.py")]),
            ScriptedTurn(text="It prints 1."),
        ],
        mode="act",
        make_sandbox=lambda snapshot, files: FakeSandbox(AdmittedSnapshotFiles(factory, reader)),
    )
    await world.say("What does a.py do?", key="k1")
    told = [m.text for m in world.model.requests[-1].messages if m.role == "tool"]
    assert told and "print(1)" in told[0]
    assert reader.asked == ["a.py"] and await world.status() == "idle"
