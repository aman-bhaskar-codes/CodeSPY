/**
 * A zip writer for the browser: deflate through the platform's CompressionStream, no dependency.
 * Written to match what the admission policy reads (regular files, forward-slash relative paths, no directories,
 * no symlinks, no encryption, no zip64): the writer refuses more than 65,535 entries or a 4 GiB archive.
 */

export interface ZipInput {
  /** Relative, forward-slash path with no leading slash. */
  path: string;
  data: Uint8Array;
}

export const MAX_ZIP_ENTRIES = 65_535;
const MAX_ZIP_BYTES = 0xffff_ffff;

const CRC_TABLE = (() => {
  const table = new Uint32Array(256);
  for (let n = 0; n < 256; n++) {
    let c = n;
    for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
    table[n] = c >>> 0;
  }
  return table;
})();

export function crc32(data: Uint8Array): number {
  let c = 0xffffffff;
  for (let i = 0; i < data.length; i++)
    c = CRC_TABLE[(c ^ data[i]) & 0xff] ^ (c >>> 8);
  return (c ^ 0xffffffff) >>> 0;
}

async function deflateRaw(data: Uint8Array): Promise<Uint8Array> {
  const source = new ReadableStream<BufferSource>({
    start(controller) {
      controller.enqueue(data as BufferSource);
      controller.close();
    },
  });
  const stream = source.pipeThrough(new CompressionStream("deflate-raw"));
  return new Uint8Array(await new Response(stream).arrayBuffer());
}

function dosTime(date: Date): { time: number; date: number } {
  const year = Math.max(1980, date.getFullYear());
  return {
    time:
      (date.getHours() << 11) |
      (date.getMinutes() << 5) |
      (date.getSeconds() >> 1),
    date: ((year - 1980) << 9) | ((date.getMonth() + 1) << 5) | date.getDate(),
  };
}

const textEncoder = new TextEncoder();

export function safeZipPath(path: string): boolean {
  return (
    path.length > 0 &&
    !path.startsWith("/") &&
    !path.includes("\\") &&
    !path
      .split("/")
      .some((part) => part === "" || part === "." || part === "..")
  );
}

/** Builds the archive. ``now`` is injectable so a test gets the same bytes every time. */
export async function buildZip(
  files: readonly ZipInput[],
  now: Date = new Date(),
): Promise<Blob> {
  if (files.length > MAX_ZIP_ENTRIES)
    throw new RangeError("too many files for one archive");
  const stamp = dosTime(now);
  const parts: BlobPart[] = [];
  const central: Uint8Array[] = [];
  let offset = 0;
  for (const file of files) {
    if (!safeZipPath(file.path)) throw new RangeError("unsafe path in archive");
    const name = textEncoder.encode(file.path);
    const compressed = file.data.length
      ? await deflateRaw(file.data)
      : new Uint8Array(0);
    const useDeflate =
      file.data.length > 0 && compressed.length < file.data.length;
    const body = useDeflate ? compressed : file.data;
    const crc = crc32(file.data);
    const header = new DataView(new ArrayBuffer(30));
    header.setUint32(0, 0x04034b50, true);
    header.setUint16(4, 20, true);
    header.setUint16(6, 0x0800, true); // names are UTF-8
    header.setUint16(8, useDeflate ? 8 : 0, true);
    header.setUint16(10, stamp.time, true);
    header.setUint16(12, stamp.date, true);
    header.setUint32(14, crc, true);
    header.setUint32(18, body.length, true);
    header.setUint32(22, file.data.length, true);
    header.setUint16(26, name.length, true);
    header.setUint16(28, 0, true);
    const entry = new DataView(new ArrayBuffer(46));
    entry.setUint32(0, 0x02014b50, true);
    entry.setUint16(4, 20, true);
    entry.setUint16(6, 20, true);
    entry.setUint16(8, 0x0800, true);
    entry.setUint16(10, useDeflate ? 8 : 0, true);
    entry.setUint16(12, stamp.time, true);
    entry.setUint16(14, stamp.date, true);
    entry.setUint32(16, crc, true);
    entry.setUint32(20, body.length, true);
    entry.setUint32(24, file.data.length, true);
    entry.setUint16(28, name.length, true);
    entry.setUint32(38, 0o100644 << 16, true); // a regular file, mode 0644
    entry.setUint32(42, offset, true);
    parts.push(header.buffer, name, body as BlobPart);
    central.push(new Uint8Array(entry.buffer), name);
    offset += 30 + name.length + body.length;
    if (offset > MAX_ZIP_BYTES) throw new RangeError("archive too large");
  }
  const centralSize = central.reduce((n, c) => n + c.length, 0);
  const end = new DataView(new ArrayBuffer(22));
  end.setUint32(0, 0x06054b50, true);
  end.setUint16(8, files.length, true);
  end.setUint16(10, files.length, true);
  end.setUint32(12, centralSize, true);
  end.setUint32(16, offset, true);
  return new Blob([...parts, ...(central as BlobPart[]), end.buffer], {
    type: "application/zip",
  });
}
