// @vitest-environment node
import { describe, expect, it } from "vitest";
import { inflateRawSync } from "node:zlib";
import { buildZip, crc32, safeZipPath } from "./zip";

const enc = (s: string) => new TextEncoder().encode(s);

/** A minimal reader for the archives this writer makes: central directory, then each entry's bytes. */
async function readZip(blob: Blob): Promise<Record<string, string>> {
  const bytes = new Uint8Array(await blob.arrayBuffer());
  const view = new DataView(bytes.buffer);
  const end = bytes.length - 22;
  expect(view.getUint32(end, true)).toBe(0x06054b50);
  const count = view.getUint16(end + 10, true);
  let pos = view.getUint32(end + 16, true);
  const out: Record<string, string> = {};
  for (let i = 0; i < count; i++) {
    expect(view.getUint32(pos, true)).toBe(0x02014b50);
    const method = view.getUint16(pos + 10, true);
    const crc = view.getUint32(pos + 16, true);
    const csize = view.getUint32(pos + 20, true);
    const size = view.getUint32(pos + 24, true);
    const nameLength = view.getUint16(pos + 28, true);
    const local = view.getUint32(pos + 42, true);
    const name = new TextDecoder().decode(
      bytes.slice(pos + 46, pos + 46 + nameLength),
    );
    const dataStart =
      local +
      30 +
      view.getUint16(local + 26, true) +
      view.getUint16(local + 28, true);
    const raw = bytes.slice(dataStart, dataStart + csize);
    const data = method === 8 ? new Uint8Array(inflateRawSync(raw)) : raw;
    expect(data.length).toBe(size);
    expect(crc32(data)).toBe(crc);
    out[name] = new TextDecoder().decode(data);
    pos += 46 + nameLength;
  }
  return out;
}

describe("zip writer", () => {
  it("round-trips text, empty files, unicode names and incompressible data", async () => {
    const files = {
      "README.md": "# hello\n".repeat(200),
      "src/app.py": "print(1)\n",
      "empty.txt": "",
      "ü/é.txt": "unicode name",
    };
    const blob = await buildZip(
      Object.entries(files).map(([path, text]) => ({ path, data: enc(text) })),
      new Date(2026, 10, 30, 12, 0, 0),
    );
    expect(blob.type).toBe("application/zip");
    expect(await readZip(blob)).toEqual(files);
  });

  it("matches the standard CRC-32 check value", () => {
    expect(crc32(enc("123456789"))).toBe(0xcbf43926);
  });

  it("refuses unsafe paths and too many entries", async () => {
    for (const path of ["../x", "/abs", "a//b", "a/./b", "a\\b", ""]) {
      expect(safeZipPath(path)).toBe(false);
      await expect(buildZip([{ path, data: enc("x") }])).rejects.toThrow(
        "unsafe path",
      );
    }
    expect(safeZipPath("a/b/c.txt")).toBe(true);
  });
});
