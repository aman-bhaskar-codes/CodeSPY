import { useState } from "react";
import {
  useInfiniteQuery,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { api, ApiError, type BinaryPart } from "../../api/client";
import { Button } from "../../ui/Button";
import { InlineNotice } from "../../ui/InlineNotice";
import { Panel } from "../../ui/Panel";
import { useWindowedRows } from "../../ui/useWindowedRows";
import { BundlePanel } from "./BundlePanel";
import { HexView } from "./HexView";

interface Props {
  repositoryId: string;
  snapshotId: string;
  csrfToken: string;
}

const PARTS: { part: BinaryPart; label: string; columns: string[] }[] = [
  {
    part: "sections",
    label: "Sections",
    columns: ["name", "region", "virtual_size", "flags", "entropy"],
  },
  { part: "imports", label: "Imports", columns: ["library", "name"] },
  { part: "exports", label: "Exports", columns: ["name", "address"] },
  {
    part: "strings",
    label: "Strings (redacted)",
    columns: ["encoding", "text", "redacted", "region"],
  },
  {
    part: "disassembly",
    label: "Disassembly",
    columns: ["label", "architecture", "region"],
  },
  {
    part: "packer_indicators",
    label: "Packing",
    columns: ["kind", "detail"],
  },
  { part: "diagnostics", label: "Diagnostics", columns: ["code", "message"] },
];

/** A byte region as "offset+length", in hex, which is how reverse engineers read them. */
export function regionText(value: unknown): string {
  if (!value || typeof value !== "object") return "";
  const r = value as { file_offset?: number; length?: number };
  if (typeof r.file_offset !== "number" || typeof r.length !== "number")
    return "";
  return `0x${r.file_offset.toString(16)}+${r.length}`;
}

function cell(column: string, value: unknown): string {
  if (column === "region") return regionText(value);
  if (column === "address" && typeof value === "number")
    return `0x${value.toString(16)}`;
  if (Array.isArray(value)) return value.join(", ");
  if (value === null || value === undefined) return "";
  return String(value);
}

function problem(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.code === "analysis_unavailable")
      return "Analysis is not available in this deployment.";
    return `Request failed (${error.code}).`;
  }
  return "Request failed.";
}

export function BinaryWorkbench(props: Props) {
  return (
    <BinaryWorkbenchState
      key={`${props.repositoryId}:${props.snapshotId}`}
      {...props}
    />
  );
}

function BinaryWorkbenchState({ repositoryId, snapshotId, csrfToken }: Props) {
  const queryClient = useQueryClient();
  const [selected, setSelected] = useState<string | null>(null);
  const [part, setPart] = useState<BinaryPart>("sections");
  const [showReport, setShowReport] = useState(false);
  const [showHex, setShowHex] = useState(false);
  const scope = [repositoryId, snapshotId];
  const summary = useQuery({
    queryKey: ["binary-summary", ...scope],
    queryFn: () => api.binarySummary(repositoryId, snapshotId),
  });
  const files = useQuery({
    queryKey: ["binary-files", ...scope],
    queryFn: () => api.binaryFiles(repositoryId, snapshotId),
    enabled: Boolean(summary.data),
  });
  const fileId = selected ?? files.data?.items[0]?.file_id ?? null;
  const overview = useQuery({
    queryKey: ["binary-overview", ...scope, fileId],
    queryFn: () => api.binaryOverview(repositoryId, snapshotId, fileId!),
    enabled: Boolean(fileId),
  });
  const rows = useInfiniteQuery({
    queryKey: ["binary-part", ...scope, fileId, part],
    queryFn: ({ pageParam }) =>
      api.binaryPart(repositoryId, snapshotId, fileId!, part, pageParam),
    initialPageParam: 0,
    getNextPageParam: (last) => last.next_offset ?? undefined,
    enabled: Boolean(fileId),
  });
  const report = useQuery({
    queryKey: ["binary-report", ...scope],
    queryFn: () => api.binaryReportMarkdown(repositoryId, snapshotId),
    enabled: showReport && Boolean(summary.data),
  });
  const analyze = useMutation({
    mutationFn: () =>
      api.binaryAnalyze(repositoryId, snapshotId, csrfToken, undefined),
    onSuccess: () =>
      void queryClient.invalidateQueries({
        queryKey: ["binary-summary", ...scope],
      }),
  });
  const columns = PARTS.find((p) => p.part === part)!.columns;
  const items = rows.data?.pages.flatMap((p) => p.items) ?? [];
  const windowed = useWindowedRows(items.length);
  return (
    <Panel id="binary-analysis" title="Binary facts">
      <p className="muted">
        Static facts about native binaries (ELF, PE, Mach-O). Samples are never
        run. Strings are redacted before they are stored.
      </p>
      {summary.isError && (
        <InlineNotice tone="danger">{problem(summary.error)}</InlineNotice>
      )}
      {summary.data === null && (
        <div>
          <p role="status">No binary analysis has been published yet.</p>
          <Button pending={analyze.isPending} onClick={() => analyze.mutate()}>
            Analyze binaries
          </Button>
          {analyze.isSuccess && (
            <p role="status">
              Analysis queued. This page refreshes when it is published; reload
              it to check again.
            </p>
          )}
          {analyze.isError && (
            <InlineNotice tone="danger">{problem(analyze.error)}</InlineNotice>
          )}
        </div>
      )}
      {summary.data && (
        <>
          <p role="status">
            {summary.data.files} binary files (
            {Object.entries(summary.data.formats)
              .map(([k, v]) => `${v} ${k.toUpperCase()}`)
              .join(", ")}
            ): {summary.data.sections} sections, {summary.data.imports} imports,{" "}
            {summary.data.exports} exports, {summary.data.strings} strings.
          </p>
          <label>
            File{" "}
            <select
              aria-label="Binary file"
              value={fileId ?? ""}
              onChange={(e) => setSelected(e.target.value)}
            >
              {files.data?.items.map((f) => (
                <option key={f.file_id} value={f.file_id}>
                  {f.path} ({f.format}, {f.architecture})
                </option>
              ))}
            </select>
          </label>
          {overview.data && (
            <p>
              {overview.data.bits}-bit,{" "}
              {overview.data.little_endian ? "little" : "big"}-endian,{" "}
              {overview.data.size} bytes, status {overview.data.summary.status}.
              Toolchain {overview.data.toolchain}.
            </p>
          )}
          <div role="tablist" aria-label="Binary facts">
            {PARTS.map((p) => (
              <button
                key={p.part}
                role="tab"
                type="button"
                aria-selected={part === p.part}
                onClick={() => setPart(p.part)}
              >
                {p.label}
                {overview.data ? ` (${overview.data.counts[p.part] ?? 0})` : ""}
              </button>
            ))}
          </div>
          <div
            role="region"
            tabIndex={0}
            aria-label={`${part} rows`}
            {...windowed.scroll}
          >
            <table
              aria-label={`${part} of the selected binary`}
              aria-rowcount={items.length + 1}
            >
              <thead>
                <tr>
                  {columns.map((c) => (
                    <th key={c}>{c.replaceAll("_", " ")}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {windowed.padTop > 0 && (
                  <tr aria-hidden style={{ height: windowed.padTop }} />
                )}
                {items.slice(windowed.start, windowed.end).map((item, i) => (
                  <tr
                    key={windowed.start + i}
                    aria-rowindex={windowed.start + i + 2}
                    style={{ height: 28 }}
                  >
                    {columns.map((c) => (
                      <td key={c} style={{ whiteSpace: "nowrap" }}>
                        {cell(c, item[c])}
                      </td>
                    ))}
                  </tr>
                ))}
                {windowed.padBottom > 0 && (
                  <tr aria-hidden style={{ height: windowed.padBottom }} />
                )}
              </tbody>
            </table>
          </div>
          {items.length === 0 && !rows.isPending && (
            <p className="muted">Nothing was found for this view.</p>
          )}
          {rows.hasNextPage && (
            <Button
              pending={rows.isFetchingNextPage}
              onClick={() => void rows.fetchNextPage()}
            >
              Load more
            </Button>
          )}
          {overview.data && fileId && (
            <div style={{ marginTop: 12 }}>
              <Button onClick={() => setShowHex((v) => !v)}>
                {showHex ? "Hide hex view" : "Show hex view"}
              </Button>
              {showHex && (
                <HexView
                  key={fileId}
                  repositoryId={repositoryId}
                  snapshotId={snapshotId}
                  fileId={fileId}
                  size={overview.data.size}
                />
              )}
            </div>
          )}
          <BundlePanel repositoryId={repositoryId} snapshotId={snapshotId} />
          <div style={{ marginTop: 12 }}>
            <Button onClick={() => setShowReport((v) => !v)}>
              {showReport ? "Hide report" : "Show report"}
            </Button>
          </div>
          {showReport && report.data && (
            <pre aria-label="Binary report">{report.data.markdown}</pre>
          )}
          {showReport && report.isError && (
            <InlineNotice tone="danger">{problem(report.error)}</InlineNotice>
          )}
        </>
      )}
    </Panel>
  );
}
