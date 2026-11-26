import type { AgentViewModel } from "../state/viewModel";
import styles from "./AgentPanel.module.css";

/** The output of the commands the agent ran, as read-only text in the bottom panel. */
export function AgentLog({ view }: { view: AgentViewModel | undefined }) {
  const runs = (view?.timeline ?? [])
    .filter((item) => item.kind === "tool")
    .map((item) => view!.tools[item.id]!)
    .filter((tool) => tool.toolClass === "exec");
  if (runs.length === 0)
    return (
      <p className={styles.muted}>The agent has not run any command yet.</p>
    );
  return (
    <ol className={styles.logList} aria-label="Agent command output">
      {runs.map((tool) => (
        <li key={tool.id}>
          <p className={styles.logCommand}>
            <span aria-hidden="true">$ </span>
            <code>{tool.argsPreview || tool.tool}</code>
          </p>
          <pre className={styles.output}>
            {tool.stdout + tool.stderr || "(no output yet)"}
          </pre>
        </li>
      ))}
    </ol>
  );
}
