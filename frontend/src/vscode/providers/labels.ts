import { getService } from "@codingame/monaco-vscode-api";
import { ILabelService } from "@codingame/monaco-vscode-api/vscode/vs/platform/label/common/label.service";

export interface LabelNames {
  repositoryName: string;
  snapshotId: string;
  sessionId: string;
}

/** Display names, so tabs and breadcrumbs read like an ordinary folder (plan section 8.1). */
export const snapshotLabel = (n: LabelNames) =>
  `${n.repositoryName} @ ${n.snapshotId.slice(0, 8)}`;
export const workspaceLabel = (n: LabelNames) =>
  `${n.repositoryName} (session ${n.sessionId.slice(0, 8)})`;

export async function registerLabelFormatters(
  snapshotScheme: string,
  workspaceScheme: string,
  names: LabelNames,
) {
  const labels = await getService(ILabelService);
  return [
    labels.registerFormatter({
      scheme: snapshotScheme,
      formatting: {
        label: "${path}",
        separator: "/",
        stripPathStartingSeparator: true,
        workspaceSuffix: snapshotLabel(names),
      },
    }),
    labels.registerFormatter({
      scheme: workspaceScheme,
      formatting: {
        label: "${path}",
        separator: "/",
        stripPathStartingSeparator: true,
        workspaceSuffix: workspaceLabel(names),
      },
    }),
  ];
}
