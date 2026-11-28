import { useEffect, useRef } from "react";
import styles from "./SourceEditor.module.css";

interface Props {
  path: string;
  text: string;
  reveal?: { line: number; seq: number } | null;
}

/** Plain numbered lines in a focusable region: used where Monaco cannot run or fails to load. */
export function SourceTable({ path, text, reveal }: Props) {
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
