import { getService, type IEditorGroup } from "@codingame/monaco-vscode-api";
import {
  IEditorService,
  ITextFileService,
  IWorkspaceContextService,
} from "@codingame/monaco-vscode-api/services";
import { SIDE_GROUP } from "@codingame/monaco-vscode-api/vscode/vs/workbench/services/editor/common/editorService";
import { URI } from "@codingame/monaco-vscode-api/vscode/vs/base/common/uri";
import {
  registerEditorPane,
  SimpleEditorInput,
  SimpleEditorPane,
} from "@codingame/monaco-vscode-workbench-service-override";
import { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import * as vscode from "vscode";
import { Button } from "../../ui/Button";
import styles from "./livePreview.module.css";

const PREVIEW_ID = "codespy.editors.livePreview";
const addressPattern = /^(\d{4,5})(\/(?!\/)[^\s\\]*)?$/;

function parseAddress(address: string) {
  const match = address.trim().match(addressPattern);
  if (!match) return null;
  const port = Number(match[1]);
  if (port < 1024 || port > 65535) return null;
  const { pathname, search, hash } = new URL(
    match[2] ?? "/",
    "http://localhost",
  );
  return { port, path: pathname + search + hash };
}

class PreviewInput extends SimpleEditorInput {
  constructor(
    readonly sessionId: string,
    readonly port: number,
    readonly path: string,
  ) {
    super(
      URI.from({
        scheme: "codespy-preview",
        authority: sessionId,
        path: `/${port}${path}`,
      }),
    );
    this.setName(`Live Preview · ${port}`);
  }

  override get typeId() {
    return PREVIEW_ID;
  }

  override matches(other: Parameters<SimpleEditorInput["matches"]>[0]) {
    return (
      other instanceof PreviewInput &&
      other.resource?.toString() === this.resource?.toString()
    );
  }
}

function LivePreview({ input }: { input: PreviewInput }) {
  const [revision, setRevision] = useState(0);
  const [refreshOnSave, setRefreshOnSave] = useState(true);
  const reload = () => setRevision((current) => current + 1);
  useEffect(() => {
    if (!refreshOnSave) return;
    let active = true;
    let subscription: { dispose(): void } | undefined;
    let timer: ReturnType<typeof setTimeout> | undefined;
    void Promise.all([
      getService(ITextFileService),
      getService(IWorkspaceContextService),
    ]).then(([textFiles, workspace]) => {
      if (!active) return;
      subscription = textFiles.files.onDidSave(({ model }) => {
        if (!workspace.getWorkspaceFolder(model.resource)) return;
        clearTimeout(timer);
        timer = setTimeout(() => setRevision((current) => current + 1), 250);
      });
    });
    return () => {
      active = false;
      clearTimeout(timer);
      subscription?.dispose();
    };
  }, [refreshOnSave]);

  const session = encodeURIComponent(input.sessionId);
  const source = `/api/v1/agent-sessions/${session}/ports/${input.port}/open${input.path === "/" ? "" : input.path}`;
  return (
    <section className={styles.preview} aria-label="Live preview">
      <div className={styles.toolbar}>
        <Button onClick={reload}>Refresh</Button>
        <label>
          <input
            type="checkbox"
            checked={refreshOnSave}
            onChange={(event) => setRefreshOnSave(event.currentTarget.checked)}
          />
          Refresh on save
        </label>
        <span
          className={styles.address}
          title={`Port ${input.port}${input.path}`}
        >
          Port {input.port} · {input.path}
        </span>
      </div>
      <iframe
        className={styles.frame}
        key={revision}
        title="Workspace app preview"
        sandbox="allow-scripts allow-same-origin allow-forms"
        referrerPolicy="no-referrer"
        src={source}
      />
    </section>
  );
}

class PreviewPane extends SimpleEditorPane {
  constructor(group: IEditorGroup) {
    super(PREVIEW_ID, group);
  }

  initialize() {
    const container = document.createElement("div");
    container.style.height = "100%";
    return container;
  }

  async renderInput(input: PreviewInput) {
    const root = createRoot(this.container);
    root.render(<LivePreview input={input} />);
    return { dispose: () => root.unmount() };
  }
}

registerEditorPane(PREVIEW_ID, "Live Preview", PreviewPane, [PreviewInput]);

export async function openLivePreview(sessionId: string) {
  const value = await vscode.window.showInputBox({
    title: "Open Live Preview",
    prompt: "Enter the dev server port and optional page path",
    placeHolder: "3000 or 3000/app",
    validateInput: (text) =>
      parseAddress(text)
        ? undefined
        : "Enter a port from 1024 to 65535 and an optional path.",
  });
  const address = value && parseAddress(value);
  if (!address) return;
  await showLivePreview(sessionId, address.port, address.path);
}

export async function showLivePreview(
  sessionId: string,
  port: number,
  path: string,
) {
  const input = new PreviewInput(sessionId, port, path);
  const editors = await getService(IEditorService);
  const existing = editors.findEditors(input.resource!)[0];
  await editors.openEditor(
    input,
    { pinned: true, preserveFocus: true },
    existing?.groupId ?? SIDE_GROUP,
  );
}
