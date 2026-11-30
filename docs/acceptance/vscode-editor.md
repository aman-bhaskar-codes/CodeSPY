# VSC-4: editor behaviour on CodeSPY's file systems

Status: **partial**. Native editor behaviour was confirmed for text, images and unknown file types on the workspace provider. Language grammars cover only five languages, and the plan's
`editor.spec` and `diff.spec` were not written.

## Confirmed live (local API, workbench dev server)
- A Python file (`tokens.py`) opens with VS Code's own editor and Python highlighting; its diff against the starting snapshot opens in VS Code's diff editor (VSC-9).
- A PNG written to the workspace opens in VS Code's **native Image Preview** editor from the provider's bytes (the 1-pixel test image shows as an empty canvas).
- A file type with no grammar (`config.toml`) opens as **Plain Text** with the editor's normal behaviour.
- Saving, conflict handling, rename, delete and new file were confirmed earlier (VSC-2).

## Changed
- A 413 from the file routes (a file over the 8 MiB workspace limit) now maps to VS Code's own `FileTooLarge` error instead of `NoPermissions`, so the editor uses its wording and flow for files it was refused for size.
  The plan's table said `NoPermissions`; this follows what VS Code expects. The error-mapping test table was updated.

## Not done
- **Grammars:** only Python, TypeScript, JavaScript, JSON and Markdown are installed (`@codingame/monaco-vscode-*-default-extension`). Go, Rust, Java, C and C++, Ruby, PHP, Swift, shell, YAML, TOML, HTML and CSS open as Plain Text.
  Adding them means installing more `@codingame` grammar packages (a download, so it needs the owner's go-ahead), or shipping our own TextMate grammars.
- A file over 8 MiB cannot be created through the routes (the limit applies on write), so the large-file read path was not exercised live; only the error mapping is tested.
- A non-image binary file (the "binary file" placeholder) was not opened.
- `editor.spec` and `diff.spec` Playwright suites; the keyboard-only and screen-reader checks of the editor.
