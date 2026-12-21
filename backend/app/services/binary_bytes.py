"""The structure-only byte window of a binary (ADR 0017): headers and code shown, data masked.

The visible set is derived from the published facts, not from the sample: the bytes before the
first section's file offset (the headers and tables that precede section data) and the file regions
of sections flagged ``execute`` or ``code``. Every other byte, including the data and resource
sections, overlay and trailing tables, is masked. Code can still hold inline constants, so this
narrows what is served; it is not a guarantee that no secret is visible.
"""

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.binary_facts import (
    MAX_BYTES_WINDOW,
    BinaryBytesSegmentV1,
    BinaryBytesWindowV1,
    BinaryFileFactsV1,
)
from app.ports.object_store import ObjectStore
from app.ports.source_reader import SourceReaderPort
from app.services import binary_reads
from app.services.source_view import SourceViewService


def visible_ranges(facts: BinaryFileFactsV1) -> list[tuple[int, int, str, str | None]]:
    """Sorted, non-overlapping ``(start, end, kind, section)`` ranges that may be shown."""
    sized = [s for s in facts.sections if s.region.length > 0 and "bss" not in s.flags]
    ranges: list[tuple[int, int, str, str | None]] = []
    if sized:
        first = min(s.region.file_offset for s in sized)
        if first > 0:
            ranges.append((0, min(first, facts.size), "header", None))
    for section in sized:
        if "execute" in section.flags or "code" in section.flags:
            start = section.region.file_offset
            end = min(start + section.region.length, facts.size)
            if end > start:
                ranges.append((start, end, "code", section.name))
    ranges.sort()
    merged: list[tuple[int, int, str, str | None]] = []
    for start, end, kind, name in ranges:
        if merged and start < merged[-1][1]:  # overlap: keep the earlier range, clip this one
            start = merged[-1][1]
            if start >= end:
                continue
        merged.append((start, end, kind, name))
    return merged


def window(facts: BinaryFileFactsV1, raw: bytes, offset: int, length: int) -> BinaryBytesWindowV1:
    """Up to ``MAX_BYTES_WINDOW`` bytes from ``offset``, split into shown and masked segments."""
    if len(raw) != facts.size:
        raise ValueError("bytes do not match the published size")
    offset = max(0, min(offset, len(raw)))
    end = min(len(raw), offset + max(0, min(length, MAX_BYTES_WINDOW)))
    segments: list[BinaryBytesSegmentV1] = []
    cursor = offset
    for start, stop, kind, name in visible_ranges(facts):
        if stop <= cursor or start >= end:
            continue
        if start > cursor:
            segments.append(
                BinaryBytesSegmentV1(offset=cursor, length=start - cursor, kind="masked")
            )
            cursor = start
        piece_end = min(stop, end)
        segments.append(
            BinaryBytesSegmentV1(
                offset=cursor,
                length=piece_end - cursor,
                kind="header" if kind == "header" else "code",
                section=name,
                hex=raw[cursor:piece_end].hex(),
            )
        )
        cursor = piece_end
    if cursor < end:
        segments.append(BinaryBytesSegmentV1(offset=cursor, length=end - cursor, kind="masked"))
    return BinaryBytesWindowV1(
        file_id=facts.file_id,
        path=facts.path,
        sha256=facts.sha256,
        total_size=len(raw),
        offset=offset,
        length=end - offset,
        segments=tuple(segments),
        next_offset=end if end < len(raw) else None,
    )


async def read_window(
    s: AsyncSession,
    store: ObjectStore,
    reader: SourceReaderPort | None,
    org_id: UUID,
    principal: UUID,
    repository_id: UUID,
    snapshot_id: UUID,
    file_id: UUID,
    offset: int,
    length: int,
) -> BinaryBytesWindowV1 | None:
    """The masked window of a published binary, or none when it has no published facts.

    Raises ``SourceReaderUnavailable`` when the reader is missing or the file is over its limit.
    """
    facts = await binary_reads.file_facts(s, org_id, principal, repository_id, snapshot_id, file_id)
    if facts is None:
        return None
    raw = await SourceViewService(s, store, reader=reader).verified_bytes(
        org_id, repository_id, snapshot_id, file_id
    )
    return window(facts, raw, offset, length)
