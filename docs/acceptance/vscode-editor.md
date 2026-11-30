# VSC-4: editor behaviour on CodeSPY's file systems

Status: **partial**. Native editor behaviour was confirmed for text, images and unknown file types on the workspace provider, and 16 more language grammars are installed (2026-12-01).
The plan's `editor.spec` and `diff.spec` were not written.

## Confirmed live (local API, workbench dev server)
- A Python file (`tokens.py`) opens with VS Code's own editor and Python highlighting; its diff against the starting snapshot opens in VS Code's diff editor (VSC-9).
- A PNG written to the workspace opens in VS Code's **native Image Preview** editor from the provider's bytes (the 1-pixel test image shows as an empty canvas).
- A file type with no grammar (`config.toml`) opens as **Plain Text** with the editor's normal behaviour.
- Saving, conflict handling, rename, delete and new file were confirmed earlier (VSC-2).

## Grammars installed (owner approved the download, 2026-12-01)
Sixteen `@codingame/monaco-vscode-*-default-extension` packages at 40.1.1, pinned exactly with `npm install --ignore-scripts` (lockfile integrity hashes recorded): **go, rust, java, cpp (C and C++),
ruby, php, swift, shellscript, yaml, html, css, xml, sql, docker, make, ini**, about 2.9 MB unpacked in all (cpp alone 1.9 MB). They match the languages the analyzers cover plus the config and web formats
that show up in most repositories. Imported in `bootstrap.ts` next to the existing five. The workbench production build still builds. Verified live: `main.go` Go, `lib.rs` Rust, `ci.yml` YAML, `Dockerfile` Docker,
`run.sh` Shell Script, `Main.java` Java, `index.html` HTML, each shown in the status bar, with HTML tag colouring visible. Not checked: highlighting quality per language, and the load-time cost of the added
grammars (they load with the workbench, not lazily).

## Changed
- A 413 from the file routes (a file over the 8 MiB workspace limit) now maps to VS Code's own `FileTooLarge` error instead of `NoPermissions`, so the editor uses its wording and flow for files it was refused for size.
  The plan's table said `NoPermissions`; this follows what VS Code expects. The error-mapping test table was updated.

## Not done
- **Grammars still missing:** TOML (there is no `@codingame` package for it; `.toml` stays Plain Text), C# and PowerShell, Kotlin, Lua, R and others were not added.
- A file over 8 MiB cannot be created through the routes (the limit applies on write), so the large-file read path was not exercised live; only the error mapping is tested.
- A non-image binary file (the "binary file" placeholder) was not opened.
- `editor.spec` and `diff.spec` Playwright suites; the keyboard-only and screen-reader checks of the editor.
