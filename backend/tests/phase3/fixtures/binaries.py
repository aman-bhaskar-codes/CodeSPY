"""Tiny native binaries built byte by byte (no third-party files) for the RE tests."""

import struct

CODE_X64 = bytes.fromhex(
    "554889e5b82a0000005dc3"
)  # push rbp; mov rbp,rsp; mov eax,42; pop rbp; ret
TEXT_STRINGS = b"hello from the fixture\x00AKIAIOSFODNN7EXAMPLE\x00x\x00"


def elf64(code: bytes = CODE_X64, data: bytes = TEXT_STRINGS) -> bytes:
    """ELF64 x86-64 executable: .text, .rodata, .shstrtab, no program headers beyond one PT_LOAD."""
    names = b"\x00.text\x00.rodata\x00.shstrtab\x00"
    n_text, n_ro, n_str = 1, 7, 15
    ehsize, phsize, shsize = 64, 56, 64
    off_text = 0x78  # after ehdr + one phdr
    off_ro = off_text + len(code)
    off_str = off_ro + len(data)
    off_sh = (off_str + len(names) + 7) & ~7
    base = 0x400000
    header = (
        b"\x7fELF\x02\x01\x01\x00"
        + b"\x00" * 8
        + struct.pack(
            "<HHIQQQIHHHHHH",
            2,
            0x3E,
            1,
            base + off_text,
            ehsize,
            off_sh,
            0,
            ehsize,
            phsize,
            1,
            shsize,
            4,
            3,
        )
    )
    phdr = struct.pack(
        "<IIQQQQQQ", 1, 5, 0, base, base, off_ro + len(data), off_ro + len(data), 0x1000
    )

    def sh(name: int, kind: int, flags: int, addr: int, off: int, size: int) -> bytes:
        return struct.pack("<IIQQQQIIQQ", name, kind, flags, addr, off, size, 0, 0, 1, 0)

    sections = (
        b"\x00" * shsize
        + sh(n_text, 1, 6, base + off_text, off_text, len(code))
        + sh(n_ro, 1, 2, base + off_ro, off_ro, len(data))
        + sh(n_str, 3, 0, 0, off_str, len(names))
    )
    body = header + phdr + code + data + names
    return body + b"\x00" * (off_sh - len(body)) + sections


def pe64(code: bytes = CODE_X64, data: bytes = TEXT_STRINGS) -> bytes:
    """PE32+ x86-64 executable with .text and .rdata and no imports."""
    file_align, sect_align, image_base = 0x200, 0x1000, 0x140000000
    dos = b"MZ" + b"\x00" * 58 + struct.pack("<I", 0x80)
    dos += b"\x00" * (0x80 - len(dos))
    opt_size = 112 + 16 * 8
    coff = struct.pack("<HHIIIHH", 0x8664, 2, 0, 0, 0, opt_size, 0x22)
    text_raw, rd_raw = 0x200, 0x400
    optional = struct.pack(
        "<HBBIIIIIQIIHHHHHHIIIIHHQQQQII",
        0x20B,
        14,
        0,
        0x200,
        0x200,
        0,
        0x1000,
        0x1000,
        image_base,
        sect_align,
        file_align,
        6,
        0,
        0,
        0,
        6,
        0,
        0,
        0x3000,
        0x200,
        0,
        3,
        0x8160,
        0x100000,
        0x1000,
        0x100000,
        0x1000,
        0,
        16,
    )
    optional += b"\x00" * (16 * 8)

    def section(name: bytes, vsize: int, va: int, raw_size: int, raw: int, flags: int) -> bytes:
        return struct.pack("<8sIIIIIIHHI", name, vsize, va, raw_size, raw, 0, 0, 0, 0, flags)

    table = section(b".text", len(code), 0x1000, 0x200, text_raw, 0x60000020) + section(
        b".rdata", len(data), 0x2000, 0x200, rd_raw, 0x40000040
    )
    headers = dos + b"PE\x00\x00" + coff + optional + table
    headers += b"\x00" * (text_raw - len(headers))
    return headers + code.ljust(0x200, b"\x00") + data.ljust(0x200, b"\x00")


def macho64(code: bytes = CODE_X64, data: bytes = TEXT_STRINGS) -> bytes:
    """Mach-O x86-64 executable: one __TEXT segment with __text and __cstring."""
    nsect, seg_size = 2, 72 + 2 * 80
    text_off = 0x200
    cstr_off = text_off + len(code)
    total = cstr_off + len(data)

    def sect(name: bytes, seg: bytes, addr: int, size: int, off: int) -> bytes:
        return struct.pack("<16s16sQQIIIIIIII", name, seg, addr, size, off, 0, 0, 0, 0, 0, 0, 0)

    segment = struct.pack(
        "<II16sQQQQiiII", 0x19, seg_size, b"__TEXT", 0x100000000, 0x1000, 0, total, 7, 5, nsect, 0
    )
    segment += sect(b"__text", b"__TEXT", 0x100000000 + text_off, len(code), text_off)
    segment += sect(b"__cstring", b"__TEXT", 0x100000000 + cstr_off, len(data), cstr_off)
    unixthread = b""
    header = struct.pack("<IiiIIIII", 0xFEEDFACF, 0x01000007, 3, 2, 1, len(segment), 0x200085, 0)
    body = header + segment + unixthread
    body += b"\x00" * (text_off - len(body))
    return body + code + data
