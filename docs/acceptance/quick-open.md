# Acceptance: keybindings, Go to file and Go to symbol

Scope: one registry for workbench shortcuts, and two keyboard pickers over the snapshot's files and the open file's symbols.

## What exists

| Part                                                                                              | Where                                                  |
| ------------------------------------------------------------------------------------------------- | ------------------------------------------------------ |
| Keybinding registry: chords (`Mod` is Ctrl or Cmd), when-clauses, per-platform display, overrides | `frontend/src/workspace/keybindings.ts`                |
| Key handler reads the registry (palette, sidebar, panel, agent, F6 part cycling)                  | `frontend/src/workspace/useWorkbenchKeys.ts`           |
| Shared picker (combobox + listbox, ranking, 100 results shown)                                    | `frontend/src/workspace/Picker.tsx`                    |
| Go to file (Ctrl+P): every page of the inventory, ranked by name then path                        | `features/explorer/QuickOpen.tsx`, `useInventoryFiles.ts` |
| Go to symbol (Ctrl+Shift+O): symbols from the file's structural facts, then reveal its line       | `features/source/SymbolPicker.tsx`, `useOpenFiles.ts` |
| Reveal a line in Monaco, or in the plain numbered lines                                           | `MonacoView.tsx`, `SourceTable.tsx`                    |
| Client call for a file's structural facts                                                         | `api.astFileFacts` in `src/api/client.ts`              |

## Checks

1. Defaults match the keys that existed before (Ctrl/Cmd+B, J, Alt+B, Shift+P and F1, F6); the existing workbench tests pass unchanged.
2. Shortcuts are not taken from text fields or dialogs where that would break typing; Go to symbol only applies while a file is open.
3. A person's own keys (local storage, `codespy.keybindings`) replace the default for that command; unusable entries are ignored; `conflicts()` reports commands that would share a key in the same place.
4. Go to file lists files from every inventory page (up to the 2,000-file cap, which it says) and opens the chosen one in the source view.
5. Go to symbol says so when the file has no structural analysis, and does not guess symbols.
6. Both pickers are keyboard-complete (arrows, Home, End, Enter, Escape), return focus to the editor area, and pass axe (`tests/e2e/quick-open.spec.ts`).

## Limits

- Keys can be changed only through local storage; there is no settings screen yet.
- Go to symbol covers languages with structural analysis, and the file must be analysed.
