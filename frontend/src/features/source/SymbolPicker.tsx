import { useMemo } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "../../api/client";
import { Picker, type PickerItem } from "../../workspace/Picker";
import { focusedFileId, useOpenFiles } from "./useOpenFiles";

interface Props {
  open: boolean;
  repositoryId: string;
  snapshotId: string;
  onClose: () => void;
}

/** Ctrl+Shift+O: jump to a symbol of the open file, from the analysis's structural facts. */
export function SymbolPicker({
  open,
  repositoryId,
  snapshotId,
  onClose,
}: Props) {
  const activeId = useOpenFiles(focusedFileId);
  const active = useOpenFiles((s) =>
    s.files.find((f) => f.fileId === focusedFileId(s)),
  );
  const openFile = useOpenFiles((s) => s.open);
  const facts = useQuery({
    queryKey: ["ast-file-facts", repositoryId, snapshotId, activeId],
    queryFn: ({ signal }) =>
      api.astFileFacts(repositoryId, snapshotId, activeId!, signal),
    enabled: open && !!activeId,
    retry: false,
    staleTime: 60_000,
  });
  const symbols = useMemo(() => facts.data?.symbols ?? [], [facts.data]);
  const items: PickerItem[] = useMemo(
    () =>
      symbols.map((s, i) => ({
        id: String(i),
        title: s.name,
        detail: `${s.kind}${s.container ? ` in ${s.container}` : ""} · line ${s.range.start_line}`,
        keywords: s.qualified_name,
      })),
    [symbols],
  );
  const notAnalysed = facts.isError;
  return (
    <Picker
      open={open}
      label="Go to symbol"
      placeholder="Type a symbol name"
      items={items}
      emptyText={
        facts.isLoading
          ? "Loading symbols…"
          : notAnalysed
            ? "No structural analysis for this file yet"
            : "No symbols in this file"
      }
      onClose={onClose}
      onPick={(id) => {
        const symbol = symbols[Number(id)];
        if (symbol && active) openFile(active, symbol.range.start_line);
      }}
    />
  );
}
