import "@testing-library/jest-dom/vitest";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api, ApiError } from "../../api/client";
import type { BinaryBytesWindowV1 } from "../../api/generated/types.gen";
import { cellsOf, HexView } from "./HexView";

const id = "10000000-0000-4000-8000-000000000001";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

function renderIt(size = 8192) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <HexView repositoryId={id} snapshotId={id} fileId={id} size={size} />
    </QueryClientProvider>,
  );
}

function window(offset: number, next: number | null): BinaryBytesWindowV1 {
  return {
    file_id: id,
    path: "bin/tool",
    sha256: "a".repeat(64),
    total_size: 8192,
    offset,
    length: 20,
    next_offset: next,
    segments: [
      { offset, length: 4, kind: "header", section: null, hex: "7f454c46" },
      {
        offset: offset + 4,
        length: 12,
        kind: "masked",
        section: null,
        hex: null,
      },
      {
        offset: offset + 16,
        length: 4,
        kind: "code",
        section: ".text",
        hex: "90909090",
      },
    ],
  } as BinaryBytesWindowV1;
}

describe("HexView", () => {
  it("turns segments into one cell per byte and keeps masked bytes valueless", () => {
    const cells = cellsOf(window(0, null));
    expect(cells).toHaveLength(20);
    expect(cells[0]).toEqual({ byte: 0x7f, kind: "header" });
    expect(cells.slice(4, 16).every((c) => c.byte === null)).toBe(true);
  });

  it("shows hex for headers and code, bullets for masked bytes, and pages on request", async () => {
    const spy = vi
      .spyOn(api, "binaryBytes")
      .mockResolvedValueOnce(window(0, 4096))
      .mockResolvedValueOnce(window(4096, null));
    renderIt();
    const table = await screen.findByRole("table", { name: "Hex dump" });
    expect(table).toHaveTextContent("7f 45 4c 46");
    expect(table).toHaveTextContent("•• ••");
    expect(table).toHaveTextContent("90 90 90 90");
    expect(table).toHaveTextContent("00000000");
    expect(
      screen.getByRole("button", { name: "Previous bytes" }),
    ).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: "Next bytes" }));
    await waitFor(() => expect(spy).toHaveBeenLastCalledWith(id, id, id, 4096));
    expect(await screen.findByText(/00001000/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Next bytes" })).toBeDisabled();
  });

  it("explains the read limit instead of showing an empty dump", async () => {
    vi.spyOn(api, "binaryBytes").mockRejectedValue(
      new ApiError(413, "source_read_limit"),
    );
    renderIt();
    expect(
      await screen.findByText(/over the 2 MiB read limit/),
    ).toBeInTheDocument();
    expect(screen.queryByRole("table", { name: "Hex dump" })).toBeNull();
  });
});
