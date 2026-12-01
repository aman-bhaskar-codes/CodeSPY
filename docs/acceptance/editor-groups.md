# Acceptance: windowed explorer, tab reordering and split editors

## What exists

| Part                                                                                              | Where                                                      |
| ------------------------------------------------------------------------------------------------- | ---------------------------------------------------------- |
| Explorer renders only the rows in view (plus a margin) once a list passes 200 rows                | `frontend/src/features/explorer/useRowWindow.ts`, `FileTree.tsx` |
| Keyboard focus moves to rows that are not yet rendered by scrolling them into view first          | `FileTree.tsx` (`focusRow`)                                |
| Tabs reorder by dragging, or with Ctrl+Shift+Left/Right on the focused file tab                    | `frontend/src/workspace/EditorTabs.tsx`, `useOpenFiles.move` |
| Ctrl+Backslash splits the editor (focused file on the right) or closes the split                   | `keybindings.ts` (`editor.split`), `useOpenFiles.toggleSplit` |
| Dropping a tab on the editor opens that file in the split                                          | `SourceEditor.tsx`, `useOpenFiles.openInSplit`             |
| New files, Go to file and Go to symbol act on the group that has the keyboard                      | `useOpenFiles.open`, `focusedFileId`                       |

## Checks

1. With 2,000 files listed, fewer than 120 rows are in the page; End focuses the last row and Home the first (`tests/e2e/explorer-large.spec.ts`, with axe).
2. Below 200 rows nothing changes: the existing explorer tests pass unchanged.
3. Split, reorder (keyboard and drag) and drop-to-split work in the browser, and the split layout passes axe (`tests/e2e/editor-groups.spec.ts`).
4. Closing the split, or the file shown in it, leaves a consistent state (`useOpenFiles.test.ts`).

## Limits

- The explorer cap of 2,000 files (40 pages of 50) is unchanged, so the 100,000-file case is not reachable yet; windowing makes the DOM independent of list size once paging allows more.
- Windowed rows do not announce their position in the full list to screen readers.
- Only two groups, side by side; both are read-only views. Pane tabs (Overview and the like) are not draggable.
