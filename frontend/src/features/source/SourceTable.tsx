import { useEffect, useRef } from "react";
import type { EvidenceMarker } from "./evidenceMarkers";
import styles from "./SourceEditor.module.css";

const MARK = { verified: "✓", unverified: "?", contradicted: "✕" } as const;

interface Props {
  path: string;
  text: string;
  reveal?: { line: number; seq: number } | null;
  markers?: readonly EvidenceMarker[];
}

/** Plain numbered lines in a focusable region: used where Monaco cannot run or fails to load. */
export function SourceTable({ path, text, reveal, markers = [] }: Props) {
  const region = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!reveal) return;
    const row = region.current?.querySelector<HTMLElement>(
      `[data-line="${reveal.line}"]`,
    );
    row?.scrollIntoView?.({ block: "center" });
    region.current?.focus();
  }, [reveal]);
  const lines = text.replace(/\n$/, "").split("\n");
  return (
    <div
      ref={region}
      className={styles.scroll}
      role="region"
      aria-label={`Source of ${path}`}
      tabIndex={0}
    >
      <table className={styles.code}>
        <tbody>
          {lines.map((line, index) => (
            <tr
              key={index}
              data-line={index + 1}
              aria-current={reveal?.line === index + 1 ? "location" : undefined}
            >
              <th scope="row" className={styles.gutter}>
                {index + 1}
              </th>
              <td className={styles.mark}>
                {markers
                  .filter((m) => m.line === index + 1)
                  .map((m) => (
                    <span
                      key={m.claimId}
                      title={`Agent claim (${m.verdict}): ${m.text}`}
                    >
                      {MARK[m.verdict]}
                      <span className={styles.srOnly}>
                        {" "}
                        agent claim, {m.verdict}
                      </span>
                    </span>
                  ))}
              </td>
              <td>
                <code>{line || " "}</code>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
