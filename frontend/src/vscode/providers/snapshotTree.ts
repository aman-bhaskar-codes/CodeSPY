/** The directory tree of a snapshot's inventory. Pure: no editor imports. */

export interface InventoryFile {
  id: string;
  path: string;
  size_bytes: number;
  sha256: string;
}

export interface SnapshotApi {
  /** One page of the inventory; ``cursor`` is the previous page's ``next_cursor``. */
  inventory(
    cursor: string | null,
  ): Promise<{ items: InventoryFile[]; next_cursor?: string | null }>;
  /** The text of a file as the model-safe view shows it, or ``null`` when the file is omitted (binary, too large). */
  sourceText(fileId: string): Promise<{ text: string | null; reason?: string }>;
}

export type TreeNode =
  | { kind: "file"; file: InventoryFile }
  | { kind: "directory"; children: Map<string, TreeNode> };

export const MAX_SNAPSHOT_FILES = 50_000;

export class SnapshotTooLargeError extends Error {}

export function buildTree(files: readonly InventoryFile[]): TreeNode {
  const root: TreeNode = { kind: "directory", children: new Map() };
  for (const file of files) {
    const parts = file.path.split("/");
    let node = root;
    for (let i = 0; i < parts.length - 1; i++) {
      if (node.kind !== "directory") break;
      let next = node.children.get(parts[i]);
      if (!next || next.kind !== "directory") {
        next = { kind: "directory", children: new Map() };
        node.children.set(parts[i], next);
      }
      node = next;
    }
    if (node.kind === "directory")
      node.children.set(parts[parts.length - 1], { kind: "file", file });
  }
  return root;
}

export function lookup(root: TreeNode, path: string): TreeNode | undefined {
  if (path === "" || path === ".") return root;
  let node: TreeNode | undefined = root;
  for (const part of path.split("/")) {
    if (!node || node.kind !== "directory") return undefined;
    node = node.children.get(part);
  }
  return node;
}

/** Every page of the inventory, up to the file limit. */
export async function loadInventory(
  api: SnapshotApi,
): Promise<InventoryFile[]> {
  const files: InventoryFile[] = [];
  let cursor: string | null = null;
  do {
    const page = await api.inventory(cursor);
    files.push(...page.items);
    if (files.length > MAX_SNAPSHOT_FILES) throw new SnapshotTooLargeError();
    cursor = page.next_cursor ?? null;
  } while (cursor);
  return files;
}
