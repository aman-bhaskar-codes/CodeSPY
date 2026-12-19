import { TerminalExitReason } from "@codingame/monaco-vscode-api/vscode/vs/platform/terminal/common/terminal";
import { getService } from "@codingame/monaco-vscode-api";
import {
  ITerminalGroupService,
  ITerminalService,
} from "@codingame/monaco-vscode-api/services";

export async function restoreRemoteTerminals(sessionId: string) {
  const key = `codespy.remoteTerminals.${sessionId}`;
  const remembered = new Set(
    (localStorage.getItem(key) ?? "")
      .split(",")
      .filter(Boolean)
      .filter((identity) => /^[1-9]\d*:[1-9]\d*$/.test(identity)),
  );
  const terminal = await getService(ITerminalService);
  await terminal.whenConnected;
  const backend = terminal.getPrimaryBackend();
  if (!backend) return;

  if (remembered.size) {
    for (const process of await backend.listProcesses()) {
      // The backend lists orphaned processes. The saved IDs limit recovery to
      // shells previously shown in this CodeSPY session.
      if (
        !remembered.has(`${process.id}:${process.pid}`) ||
        terminal.isAttachedToTerminal(process)
      )
        continue;
      const instance = await terminal.createTerminal({
        config: { attachPersistentProcess: process },
      });
      terminal.setActiveInstance(instance);
      const groups = await getService(ITerminalGroupService);
      await groups.showPanel(false);
    }
  }

  const active = new Map<number, string>();
  const update = (identity: string, add: boolean) => {
    const ids = new Set(
      (localStorage.getItem(key) ?? "").split(",").filter(Boolean),
    );
    if (add) ids.add(identity);
    else ids.delete(identity);
    if (ids.size) localStorage.setItem(key, [...ids].join(","));
    else localStorage.removeItem(key);
  };
  const remember = ({
    instanceId,
    persistentProcessId,
    processId,
  }: (typeof terminal.instances)[number]) => {
    if (!persistentProcessId || !processId) return;
    const identity = `${persistentProcessId}:${processId}`;
    active.set(instanceId, identity);
    update(identity, true);
  };
  terminal.instances.forEach(remember);
  terminal.onAnyInstanceProcessIdReady(remember);
  terminal.onDidDisposeInstance(({ instanceId, exitReason }) => {
    const identity = active.get(instanceId);
    active.delete(instanceId);
    if (identity && exitReason !== TerminalExitReason.Shutdown)
      update(identity, false);
  });
}
