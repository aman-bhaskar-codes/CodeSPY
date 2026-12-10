import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api, ApiError } from "../../api/client";
import type { BinaryBytesWindowV1 } from "../../api/generated/types.gen";
import { Button } from "../../ui/Button";
import { InlineNotice } from "../../ui/InlineNotice";

const WINDOW = 4096;
const ROW = 16;

interface Props {
  repositoryId: string;
  snapshotId: string;
  fileId: string;
  size: number;
}

type Cell = { byte: number | null; kind: "header" | "code" | "masked" };

/** One cell per byte of the window; masked bytes carry no value at all. */
export function cellsOf(window: BinaryBytesWindowV1): Cell[] {
  const cells: Cell[] = [];
  for (const segment of window.segments) {
    for (let i = 0; i < segment.length; i += 1) {
      cells.push({
        byte: segment.hex
          ? parseInt(segment.hex.slice(i * 2, i * 2 + 2), 16)
          : null,
        kind: segment.kind,
      });
    }
  }
  return cells;
}

function ascii(cell: Cell): string {
  if (cell.byte === null) return "•";
  return cell.byte >= 0x20 && cell.byte < 0x7f
    ? String.fromCharCode(cell.byte)
    : ".";
}

function problem(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 413)
      return "This file is over the 2 MiB read limit, so its bytes are not available.";
    if (error.status === 503) return "The source reader is not available.";
  }
  return "The bytes could not be loaded.";
}

export function HexView({ repositoryId, snapshotId, fileId, size }: Props) {
  const [offset, setOffset] = useState(0);
  const bytes = useQuery({
    queryKey: ["binary-bytes", repositoryId, snapshotId, fileId, offset],
    queryFn: () => api.binaryBytes(repositoryId, snapshotId, fileId, offset),
  });
  const cells = bytes.data ? cellsOf(bytes.data) : [];
  const rows: Cell[][] = [];
  for (let i = 0; i < cells.length; i += ROW)
    rows.push(cells.slice(i, i + ROW));
  const end = Math.min(size, offset + WINDOW);
  return (
    <section aria-label="Hex view">
      <p className="muted">
        Headers and code are shown. Data, resources and every other byte are
        masked (••) and never leave the server.
      </p>
      {bytes.isError && (
        <InlineNotice tone="danger">{problem(bytes.error)}</InlineNotice>
      )}
      {bytes.data && (
        <>
          <p role="status">
            Bytes 0x{offset.toString(16)} to 0x{end.toString(16)} of {size}.
          </p>
          <div
            role="region"
            tabIndex={0}
            aria-label="Hex rows"
            style={{ overflow: "auto" }}
          >
            <table
              aria-label="Hex dump"
              style={{ fontFamily: "monospace", whiteSpace: "nowrap" }}
            >
              <tbody>
                {rows.map((row, r) => (
                  <tr key={r}>
                    <th scope="row">
                      {(offset + r * ROW).toString(16).padStart(8, "0")}
                    </th>
                    <td>
                      {row
                        .map((c) =>
                          c.byte === null
                            ? "••"
                            : c.byte.toString(16).padStart(2, "0"),
                        )
                        .join(" ")}
                    </td>
                    <td aria-hidden>{row.map(ascii).join("")}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <Button
            disabled={offset === 0}
            onClick={() => setOffset(Math.max(0, offset - WINDOW))}
          >
            Previous bytes
          </Button>{" "}
          <Button
            disabled={bytes.data.next_offset == null}
            onClick={() => setOffset(bytes.data!.next_offset ?? offset)}
          >
            Next bytes
          </Button>
        </>
      )}
    </section>
  );
}
