import styles from "./SourceEditor.module.css";

interface Props {
  path: string;
  text: string;
}

/** Plain numbered lines in a focusable region: used where Monaco cannot run or fails to load. */
export function SourceTable({ path, text }: Props) {
  const lines = text.replace(/\n$/, "").split("\n");
  return (
    <div
      className={styles.scroll}
      role="region"
      aria-label={`Source of ${path}`}
      tabIndex={0}
    >
      <table className={styles.code}>
        <tbody>
          {lines.map((line, index) => (
            <tr key={index}>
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
