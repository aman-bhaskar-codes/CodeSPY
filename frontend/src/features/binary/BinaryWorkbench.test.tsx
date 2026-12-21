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
import type {
  BinaryFileOverviewV1,
  BinaryFilePageV1,
  BinaryPartPageV1,
  BinarySnapshotSummaryV1,
} from "../../api/generated/types.gen";
import { BinaryWorkbench, regionText } from "./BinaryWorkbench";

const repo = "10000000-0000-4000-8000-000000000001";
const snapshot = "10000000-0000-4000-8000-000000000002";
const file = "10000000-0000-4000-8000-000000000003";
const hash = "a".repeat(64);

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

function renderIt() {
  vi.spyOn(api, "bundleList").mockResolvedValue({ run_id: repo, items: [] });
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <BinaryWorkbench
        repositoryId={repo}
        snapshotId={snapshot}
        csrfToken="csrf"
      />
    </QueryClientProvider>,
  );
}

const summary: BinarySnapshotSummaryV1 = {
  run_id: repo,
  snapshot_id: snapshot,
  files: 1,
  formats: { elf: 1 },
  sections: 3,
  symbols: 0,
  imports: 0,
  exports: 0,
  strings: 4,
};
const page: BinaryFilePageV1 = {
  run_id: repo,
  items: [
    {
      file_id: file,
      path: "bin/tool",
      format: "elf",
      architecture: "x86_64",
      status: "parsed",
      facts_sha256: hash,
      sections: 3,
      symbols: 0,
      imports: 0,
      exports: 0,
      strings: 4,
    },
  ],
};
const overview: BinaryFileOverviewV1 = {
  run_id: repo,
  summary: page.items[0],
  size: 311,
  bits: 64,
  little_endian: true,
  toolchain: "lief-1.0.0 capstone-5.0.9",
  counts: { sections: 3, strings: 4 },
};

function part(items: BinaryPartPageV1["items"], next: number | null = null) {
  return {
    run_id: repo,
    file_id: file,
    part: "sections",
    total: items.length,
    items,
    next_offset: next,
  } as BinaryPartPageV1;
}

describe("BinaryWorkbench", () => {
  it("offers to analyze when nothing is published and queues it", async () => {
    vi.spyOn(api, "binarySummary").mockResolvedValue(null);
    const analyze = vi
      .spyOn(api, "binaryAnalyze")
      .mockResolvedValue({ job_id: repo } as never);
    renderIt();
    fireEvent.click(
      await screen.findByRole("button", { name: "Analyze binaries" }),
    );
    await waitFor(() =>
      expect(analyze).toHaveBeenCalledWith(repo, snapshot, "csrf", undefined),
    );
    expect(await screen.findByText(/Analysis queued/)).toBeInTheDocument();
  });

  it("shows sections with hex regions and pages further rows on request", async () => {
    vi.spyOn(api, "binarySummary").mockResolvedValue(summary);
    vi.spyOn(api, "binaryFiles").mockResolvedValue(page);
    vi.spyOn(api, "binaryOverview").mockResolvedValue(overview);
    const parts = vi
      .spyOn(api, "binaryPart")
      .mockResolvedValueOnce(
        part(
          [
            {
              name: ".text",
              region: { file_offset: 120, length: 11 },
              flags: ["code"],
              virtual_size: 11,
              entropy: 3.02,
            },
          ],
          1,
        ),
      )
      .mockResolvedValueOnce(
        part([
          {
            name: ".rodata",
            region: { file_offset: 131, length: 46 },
            flags: [],
            virtual_size: 46,
            entropy: 4.1,
          },
        ]),
      );
    renderIt();
    expect(await screen.findByText(".text")).toBeInTheDocument();
    expect(screen.getByText("0x78+11")).toBeInTheDocument();
    expect(
      screen.getByText(/64-bit, little-endian, 311 bytes/),
    ).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Load more" }));
    expect(await screen.findByText(".rodata")).toBeInTheDocument();
    expect(parts).toHaveBeenLastCalledWith(repo, snapshot, file, "sections", 1);
  });

  it("switches parts and loads the report on request", async () => {
    vi.spyOn(api, "binarySummary").mockResolvedValue(summary);
    vi.spyOn(api, "binaryFiles").mockResolvedValue(page);
    vi.spyOn(api, "binaryOverview").mockResolvedValue(overview);
    const parts = vi.spyOn(api, "binaryPart").mockResolvedValue(part([]));
    const md = vi.spyOn(api, "binaryReportMarkdown").mockResolvedValue({
      digest: hash,
      markdown: "# Binary analysis report",
    });
    renderIt();
    fireEvent.click(await screen.findByRole("tab", { name: /Strings/ }));
    await waitFor(() =>
      expect(parts).toHaveBeenCalledWith(repo, snapshot, file, "strings", 0),
    );
    expect(md).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Show report" }));
    expect(await screen.findByLabelText("Binary report")).toHaveTextContent(
      "Binary analysis report",
    );
  });

  it("explains a failed request without raw errors", async () => {
    vi.spyOn(api, "binarySummary").mockRejectedValue(
      new ApiError(503, "analysis_unavailable"),
    );
    renderIt();
    expect(
      await screen.findByText("Analysis is not available in this deployment."),
    ).toBeInTheDocument();
  });

  it("formats byte regions", () => {
    expect(regionText({ file_offset: 255, length: 4 })).toBe("0xff+4");
    expect(regionText(null)).toBe("");
  });
});

describe("BinaryWorkbench with many rows", () => {
  it("renders a window of a long table, not every row", async () => {
    vi.spyOn(api, "binarySummary").mockResolvedValue(summary);
    vi.spyOn(api, "binaryFiles").mockResolvedValue(page);
    vi.spyOn(api, "binaryOverview").mockResolvedValue(overview);
    vi.spyOn(api, "binaryPart").mockResolvedValue(
      part(Array.from({ length: 100 }, (_, i) => ({ name: `s${i}` }))),
    );
    renderIt();
    expect(await screen.findByText("s0")).toBeInTheDocument();
    expect(screen.queryByText("s99")).not.toBeInTheDocument();
    expect(screen.getByRole("table")).toHaveAttribute("aria-rowcount", "101");
  });

  it("opens the masked hex view for the selected file on request only", async () => {
    vi.spyOn(api, "binarySummary").mockResolvedValue(summary);
    vi.spyOn(api, "binaryFiles").mockResolvedValue(page);
    vi.spyOn(api, "binaryOverview").mockResolvedValue(overview);
    vi.spyOn(api, "binaryPart").mockResolvedValue(part([]));
    const bytes = vi.spyOn(api, "binaryBytes").mockResolvedValue({
      file_id: file,
      path: "bin/tool",
      sha256: hash,
      total_size: 311,
      offset: 0,
      length: 4,
      next_offset: null,
      segments: [{ offset: 0, length: 4, kind: "header", hex: "7f454c46" }],
    } as never);
    renderIt();
    const open = await screen.findByRole("button", { name: "Show hex view" });
    expect(bytes).not.toHaveBeenCalled();
    fireEvent.click(open);
    expect(
      await screen.findByRole("table", { name: "Hex dump" }),
    ).toHaveTextContent("7f 45 4c 46");
    expect(bytes).toHaveBeenCalledWith(repo, snapshot, file, 0);
  });
});
