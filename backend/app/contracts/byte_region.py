"""A span of bytes in a file, shared by binary and bundle facts (ADR 0017)."""

from pydantic import Field

from app.domain.scope import Contract


class ByteRegionV1(Contract):
    """A span of the file: ``file_offset`` to ``file_offset + length``, in bytes."""

    file_offset: int = Field(ge=0, le=2**40)
    length: int = Field(ge=0, le=2**32)
    virtual_address: int | None = Field(default=None, ge=0, le=2**64 - 1)
    #: Index into ``BinaryFileFactsV1.sections`` of the section it lies in; none for headers.
    section: int | None = Field(default=None, ge=0, le=65535)
