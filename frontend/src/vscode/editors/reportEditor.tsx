import { createInstance, type IEditorGroup } from "@codingame/monaco-vscode-api";
import {
  RegisteredEditorPriority,
  registerEditor,
  registerEditorPane,
  SimpleEditorInput,
  SimpleEditorPane,
} from "@codingame/monaco-vscode-workbench-service-override";
import { createRoot, type Root } from "react-dom/client";
import { StructuralReportView } from "../../features/structure/StructuralReportView";
import report from "../../features/structure/fixtures/report.json";
import type { ArchitectureReportV1 } from "../../api/generated/types.gen";
import "../../styles/tokens.css";

const PANE_ID = "codespy.editors.report";

class ReportInput extends SimpleEditorInput {
  get typeId(): string {
    return PANE_ID;
  }
}

/** A custom editor: the existing React report view in an editor tab, opened from any `*.codespy-report` file. */
class ReportPane extends SimpleEditorPane {
  private root: Root | null = null;
  constructor(group: IEditorGroup) {
    super(PANE_ID, group);
  }
  initialize(): HTMLElement {
    const container = document.createElement("div");
    container.style.height = "100%";
    container.style.overflow = "auto";
    container.setAttribute("role", "region");
    container.setAttribute("aria-label", "Architecture report");
    return container;
  }
  async renderInput(): Promise<{ dispose(): void }> {
    this.root?.unmount();
    this.root = createRoot(this.container);
    this.root.render(
      <StructuralReportView report={report as unknown as ArchitectureReportV1} repositoryId="fixture" />,
    );
    return {
      dispose: () => {
        this.root?.unmount();
        this.root = null;
      },
    };
  }
}

registerEditorPane("codespy-report-pane", "Architecture report", ReportPane, [ReportInput]);
registerEditor(
  "*.codespy-report",
  {
    id: PANE_ID,
    label: "Architecture report",
    priority: {
      diff: RegisteredEditorPriority.default,
      editor: RegisteredEditorPriority.default,
      merge: RegisteredEditorPriority.default,
    },
  },
  { singlePerResource: true },
  {
    async createEditorInput(editorInput) {
      return { editor: await createInstance(ReportInput, editorInput.resource) };
    },
  },
);
