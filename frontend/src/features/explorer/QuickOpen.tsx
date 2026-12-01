import { useMemo } from "react";
import { Picker, type PickerItem } from "../../workspace/Picker";
import { useOpenFiles } from "../source/useOpenFiles";
import { useInventoryFiles } from "./useInventoryFiles";

interface Props {
  open: boolean;
  repositoryId: string;
  snapshotId: string;
  onClose: () => void;
}

function split(path: string): { name: string; folder: string } {
  const at = path.lastIndexOf("/");
  return at < 0
    ? { name: path, folder: "" }
    : { name: path.slice(at + 1), folder: path.slice(0, at) };
}

/** Ctrl+P: open any file of the snapshot by typing part of its name or path. */
export function QuickOpen({ open, repositoryId, snapshotId, onClose }: Props) {
  const { query, files, capped } = useInventoryFiles(repositoryId, snapshotId, {
    loadAll: open,
  });
  const openFile = useOpenFiles((s) => s.open);
  const items: PickerItem[] = useMemo(
    () =>
      files.map((f) => {
        const { name, folder } = split(f.path);
        return {
          id: f.id,
          title: name,
          detail: folder,
          keywords: f.path.replaceAll("/", " "),
        };
      }),
    [files],
  );
  const byId = useMemo(
    () => new Map(files.map((f) => [f.id, f.path])),
    [files],
  );
  return (
    <Picker
      open={open}
      label="Go to file"
      placeholder="Type a file name"
      items={items}
      emptyText={query.isLoading ? "Loading files…" : "No matching files"}
      status={
        capped
          ? "first 2,000 files only"
          : query.hasNextPage
            ? "loading more files"
            : undefined
      }
      onClose={onClose}
      onPick={(id) => {
        const path = byId.get(id);
        if (!path) return;
        openFile({ fileId: id, path });
        window.location.assign("#source-title");
      }}
    />
  );
}
