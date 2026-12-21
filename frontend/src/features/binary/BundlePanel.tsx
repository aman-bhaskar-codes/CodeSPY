import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "../../api/client";
import { InlineNotice } from "../../ui/InlineNotice";
import { regionText } from "./BinaryWorkbench";

interface Props {
  repositoryId: string;
  snapshotId: string;
}

const CAPABILITY: Record<string, string> = {
  dynamic_eval: "Runs generated code (eval, Function)",
  network_fetch: "Makes network requests",
  websocket: "Opens WebSockets",
  browser_storage: "Uses browser storage",
  electron_ipc: "Uses Electron IPC",
  node_process: "Starts or inspects processes",
  crypto: "Uses cryptography APIs",
  webassembly: "Loads WebAssembly",
};

const MAP_TEXT = {
  none: "No source map is referenced.",
  external:
    "A source map is referenced but lives outside this archive; it is never fetched.",
  inline: "The source map is embedded in the bundle.",
} as const;

/** What the static scan found in JavaScript bundles; script text is never shown. */
export function BundlePanel({ repositoryId, snapshotId }: Props) {
  const [selected, setSelected] = useState<string | null>(null);
  const list = useQuery({
    queryKey: ["bundle-list", repositoryId, snapshotId],
    queryFn: () => api.bundleList(repositoryId, snapshotId),
  });
  const fileId = selected ?? list.data?.items[0]?.file_id ?? null;
  const facts = useQuery({
    queryKey: ["bundle-facts", repositoryId, snapshotId, fileId],
    queryFn: () => api.bundleFacts(repositoryId, snapshotId, fileId!),
    enabled: Boolean(fileId),
  });
  if (list.isError || facts.isError)
    return (
      <InlineNotice tone="danger">
        Bundle facts could not be loaded.
      </InlineNotice>
    );
  if (!list.data || list.data.items.length === 0) return null;
  const f = facts.data;
  return (
    <section aria-label="JavaScript bundles" style={{ marginTop: 12 }}>
      <h3>JavaScript bundles ({list.data.items.length})</h3>
      <label>
        Bundle{" "}
        <select
          aria-label="Bundle file"
          value={fileId ?? ""}
          onChange={(e) => setSelected(e.target.value)}
        >
          {list.data.items.map((b) => (
            <option key={b.file_id} value={b.file_id}>
              {b.path} ({b.bundler})
            </option>
          ))}
        </select>
      </label>
      {f && (
        <>
          <p>
            Bundler {f.bundler}
            {f.bundler_region
              ? ` (signature at ${regionText(f.bundler_region)})`
              : ""}
            , {f.minified ? "minified" : "not minified"}, {f.size} bytes,{" "}
            {f.line_count} lines.
          </p>
          {f.truncated && (
            <InlineNotice tone="info">
              Some lists were capped, so absence of an entry proves nothing.
            </InlineNotice>
          )}
          <p>
            {MAP_TEXT[f.source_map.kind]}
            {f.source_map.kind === "inline" &&
              ` ${f.source_map.sources?.length ?? 0} original sources are named${
                f.source_map.has_sources_content ? ", with their content" : ""
              }.`}
          </p>
          {(f.source_map.sources?.length ?? 0) > 0 && (
            <ul aria-label="Original sources">
              {f.source_map.sources!.slice(0, 50).map((s) => (
                <li key={s}>{s}</li>
              ))}
            </ul>
          )}
          <h4>Capability hints</h4>
          {(f.capabilities?.length ?? 0) === 0 ? (
            <p className="muted">
              None found. Hints are text matches, not proof of behaviour.
            </p>
          ) : (
            <table aria-label="Capability hints">
              <thead>
                <tr>
                  <th>capability</th>
                  <th>matches</th>
                  <th>first at</th>
                </tr>
              </thead>
              <tbody>
                {f.capabilities!.map((c) => (
                  <tr key={c.name}>
                    <td>{CAPABILITY[c.name] ?? c.name}</td>
                    <td>{c.count}</td>
                    <td>{regionText(c.region)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          <h4>Host names</h4>
          {(f.hosts?.length ?? 0) === 0 ? (
            <p className="muted">No host names found.</p>
          ) : (
            <table aria-label="Host names">
              <thead>
                <tr>
                  <th>host</th>
                  <th>mentions</th>
                  <th>first at</th>
                </tr>
              </thead>
              <tbody>
                {f.hosts!.map((h) => (
                  <tr key={h.host}>
                    <td>{h.host}</td>
                    <td>{h.count}</td>
                    <td>{regionText(h.region)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </>
      )}
    </section>
  );
}
