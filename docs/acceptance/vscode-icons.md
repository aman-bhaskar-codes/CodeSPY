# VSC-12: file icon theme (and the state of the product icons)

Status: **partial**. The file icon theme "CodeSPY Files" is built and is the default; the product icon theme still covers only ten icons, so most of the workbench's icons are still VS Code's own Codicons.

## Built: CodeSPY Files (`frontend/src/vscode/theme/fileIcons.ts` and `icons/files/`)
- One design: a page outline with a coloured band and a small shape that says what the file is (braces for languages that use them, angle brackets for markup and shells, bars for config and tables, triangle, diamond, square, hash, image, lock,
  report bars), so the type never rests on colour alone. Folder and open-folder outlines, a plain page as the fallback, 31 kinds: Python, JavaScript, TypeScript, JSON, Markdown, Go, Rust, Java, C, C++, Ruby, PHP, Swift, shell, YAML, TOML and
  other config, HTML, CSS, XML, SQL, Docker, Make, text, images, lock files, git files, `.env`, licences, CodeSPY reports, binaries and archives. 34 SVGs, mapped by extension (more than 80), by file name (`Dockerfile`, `Makefile`, `package-lock.json`, `.gitignore`, `LICENSE`, ...) and by language id.
- The SVGs and `file-icon-theme.json` are generated from the table (`npm run build:icons:files`, Node's own TypeScript support, nothing extra to install). They live under `src/vscode/theme/icons/files/`, not `design/icons/` as the plan said, because the build bundles them.
- Registered in the core extension as an icon theme and made the default (`workbench.iconTheme`).

## Verified
- `fileIcons.test.ts` (6 tests): the checked-in files equal what the table generates; every definition has a file and every mapping names a definition; the languages the analyzers read, the common config and web formats and 40 or more extensions are covered; each SVG is a
  16-pixel, script-free single image; kinds that share an accent differ in shape; every accent reads at 3:1 or better against the side bar of the Dark, Light and High Contrast themes. **The tests found two real faults**, both fixed: the JavaScript accent was 2.96:1 on the light theme, and
  the text and licence icons had the same accent and shape.
- Live (fixture workbench): the Explorer showed the new folder outlines (closed and open) and distinct file icons for `index.ts`, `pyproject.toml`, `README.md` and the report file.

## Not done
- **The product icon theme**: it defines ten icon ids (`codespy-icons.woff`, built by `scripts/build_icons.mjs` from `design/icons/product/`). The workbench uses many more; the rest still draw Codicons, so the plan's "no Codicon glyph in the shell" and its coverage test against
  the icon registry are not met. Drawing the remaining set is a design task of its own.
- `scripts/build_icons.mjs` already fails the project's lint rules (it was committed that way) and its dependencies (`svgicons2svgfont`, `svg2ttf`, `ttf2woff`) are not installed here, so the font was not rebuilt.
- Icons were not looked at for every file type live, or in the light and high contrast themes; owner approval of the designs is not recorded.
