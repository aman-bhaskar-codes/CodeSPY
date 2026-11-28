# Acceptance: keyboard shortcuts settings

## What exists

| Part                                                                                         | Where                                                   |
| -------------------------------------------------------------------------------------------- | ------------------------------------------------------- |
| Dialog listing every command with its keys: change (press the new keys), reset one, reset all | `frontend/src/workspace/KeyboardShortcuts.tsx`          |
| Opens with Ctrl/Cmd+Comma or "Preferences: Keyboard shortcuts" in the command palette         | `keybindings.ts` (`settings.keyboard`), `WorkspaceShell.tsx` |
| Recording a chord, command names, conflict detection that respects when-clauses                | `keybindings.ts` (`chordFromEvent`, `COMMAND_LABELS`, `conflicts`) |
| Changes apply at once, are stored in this browser (`codespy.keybindings`) and survive reload   | `WorkspaceShell.tsx`, `saveOverrides`                   |

## Checks

1. A new shortcut needs Ctrl or Cmd with a key, or a function key; a bare key is refused so typing is never taken (`keybindings.test.ts`).
2. A chord already used by another command that can apply in the same place is refused with the other command's name; commands that never apply together may share one (`KeyboardShortcuts.test.tsx`).
3. In the browser: rebind the explorer toggle, the old key stops working, the new one works, and it still works after reload; the dialog passes axe (`tests/e2e/keyboard-shortcuts.spec.ts`).

## Limits

- One shortcut per command when changed (a default with two keys, like F1 and Ctrl+Shift+P, becomes the one chosen).
- Escape closes the dialog, which also ends recording; there is no separate cancel.
- Settings are per browser, not synced to the account; there is no settings screen beyond this dialog.
- Message catalogs for other languages are not started.
