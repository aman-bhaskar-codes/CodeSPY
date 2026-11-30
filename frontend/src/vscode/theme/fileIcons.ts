/**
 * CodeSPY's file icon theme (plan section 14.3): one page glyph with a coloured band and a shape that says what the file is, so the
 * type never rests on colour alone. The SVGs are generated from this table (`npm run build:icons:files`), and the theme JSON maps
 * extensions, file names and folder states to them.
 */
export type Motif =
  | "plain"
  | "braces"
  | "bars"
  | "angle"
  | "dot"
  | "square"
  | "triangle"
  | "diamond"
  | "hash"
  | "lines"
  | "image"
  | "lock"
  | "report";

export interface FileKind {
  id: string;
  accent: string;
  motif: Motif;
  extensions: string[];
  names?: string[];
  languageIds?: string[];
}

/** Accents sit where both the dark and light themes' side bars can read them (the tests check at least 3:1 on each). */
export const KINDS: FileKind[] = [
  {
    id: "python",
    accent: "#3D7FD9",
    motif: "braces",
    extensions: ["py", "pyi", "pyw"],
    languageIds: ["python"],
  },
  {
    id: "javascript",
    accent: "#AD7F0A",
    motif: "braces",
    extensions: ["js", "mjs", "cjs", "jsx"],
    languageIds: ["javascript", "javascriptreact"],
  },
  {
    id: "typescript",
    accent: "#2F7FD0",
    motif: "braces",
    extensions: ["ts", "tsx", "mts", "cts"],
    languageIds: ["typescript", "typescriptreact"],
  },
  {
    id: "json",
    accent: "#9A7B0A",
    motif: "braces",
    extensions: ["json", "jsonc", "json5"],
    languageIds: ["json", "jsonc"],
  },
  {
    id: "markdown",
    accent: "#3A86B8",
    motif: "lines",
    extensions: ["md", "markdown", "mdx"],
    languageIds: ["markdown"],
  },
  {
    id: "go",
    accent: "#1E9AA8",
    motif: "triangle",
    extensions: ["go"],
    names: ["go.mod", "go.sum"],
    languageIds: ["go"],
  },
  {
    id: "rust",
    accent: "#C4623A",
    motif: "hash",
    extensions: ["rs"],
    names: ["Cargo.toml", "Cargo.lock"],
    languageIds: ["rust"],
  },
  {
    id: "java",
    accent: "#C75A5A",
    motif: "square",
    extensions: ["java", "jar", "class"],
    languageIds: ["java"],
  },
  {
    id: "c",
    accent: "#4F7FBF",
    motif: "square",
    extensions: ["c", "h"],
    languageIds: ["c"],
  },
  {
    id: "cpp",
    accent: "#4F7FBF",
    motif: "diamond",
    extensions: ["cc", "cpp", "cxx", "hpp", "hh"],
    languageIds: ["cpp"],
  },
  {
    id: "ruby",
    accent: "#C25061",
    motif: "diamond",
    extensions: ["rb", "gemspec"],
    names: ["Gemfile", "Rakefile"],
    languageIds: ["ruby"],
  },
  {
    id: "php",
    accent: "#7C6BC4",
    motif: "dot",
    extensions: ["php"],
    languageIds: ["php"],
  },
  {
    id: "swift",
    accent: "#D1692E",
    motif: "triangle",
    extensions: ["swift"],
    languageIds: ["swift"],
  },
  {
    id: "shell",
    accent: "#3E9B5A",
    motif: "angle",
    extensions: ["sh", "bash", "zsh", "fish"],
    languageIds: ["shellscript"],
  },
  {
    id: "yaml",
    accent: "#B5547A",
    motif: "bars",
    extensions: ["yml", "yaml"],
    languageIds: ["yaml"],
  },
  {
    id: "toml",
    accent: "#A8643A",
    motif: "bars",
    extensions: ["toml", "ini", "cfg", "conf", "properties"],
    languageIds: ["toml", "ini", "properties"],
  },
  {
    id: "html",
    accent: "#D1692E",
    motif: "angle",
    extensions: ["html", "htm", "xhtml"],
    languageIds: ["html"],
  },
  {
    id: "css",
    accent: "#4F7FD9",
    motif: "hash",
    extensions: ["css", "scss", "sass", "less"],
    languageIds: ["css", "scss", "less"],
  },
  {
    id: "xml",
    accent: "#2F9A8A",
    motif: "angle",
    extensions: ["xml", "xsd", "svg", "plist"],
    languageIds: ["xml"],
  },
  {
    id: "sql",
    accent: "#8A6BC4",
    motif: "bars",
    extensions: ["sql"],
    languageIds: ["sql"],
  },
  {
    id: "docker",
    accent: "#2F86C4",
    motif: "square",
    extensions: ["dockerfile"],
    names: [
      "Dockerfile",
      "docker-compose.yml",
      "docker-compose.yaml",
      ".dockerignore",
    ],
    languageIds: ["dockerfile"],
  },
  {
    id: "make",
    accent: "#8A7A3A",
    motif: "hash",
    extensions: ["mk"],
    names: ["Makefile", "makefile", "CMakeLists.txt"],
    languageIds: ["makefile"],
  },
  {
    id: "text",
    accent: "#6B7A8F",
    motif: "lines",
    extensions: ["txt", "log", "rst"],
    languageIds: ["plaintext"],
  },
  {
    id: "image",
    accent: "#3E9B7A",
    motif: "image",
    extensions: ["png", "jpg", "jpeg", "gif", "webp", "ico", "bmp", "avif"],
  },
  {
    id: "lock",
    accent: "#7A7F8A",
    motif: "lock",
    extensions: ["lock"],
    names: [
      "package-lock.json",
      "yarn.lock",
      "uv.lock",
      "poetry.lock",
      "Pipfile.lock",
    ],
  },
  {
    id: "git",
    accent: "#C4623A",
    motif: "dot",
    extensions: [],
    names: [".gitignore", ".gitattributes", ".gitmodules"],
  },
  {
    id: "env",
    accent: "#9A8A2A",
    motif: "lock",
    extensions: ["env"],
    names: [".env", ".env.local", ".env.example"],
  },
  {
    id: "license",
    accent: "#8A7BA8",
    motif: "lines",
    extensions: [],
    names: ["LICENSE", "LICENSE.md", "LICENSE.txt", "NOTICE"],
  },
  {
    id: "report",
    accent: "#2E9A8C",
    motif: "report",
    extensions: ["codespy-report"],
  },
  {
    id: "binary",
    accent: "#7A7F8A",
    motif: "square",
    extensions: [
      "bin",
      "exe",
      "dll",
      "so",
      "dylib",
      "o",
      "a",
      "wasm",
      "elf",
      "dex",
      "apk",
    ],
  },
  {
    id: "archive",
    accent: "#8A6B3A",
    motif: "bars",
    extensions: ["zip", "tar", "gz", "tgz", "7z", "rar", "bz2", "xz"],
  },
];

const NEUTRAL = "#7C8798";

function page(accent: string, shape: string): string {
  return [
    `<path d="M3.5 1.5h6l3 3v10h-9z" fill="none" stroke="${NEUTRAL}" stroke-width="1" stroke-linejoin="round"/>`,
    `<path d="M9.5 1.5v3h3" fill="none" stroke="${NEUTRAL}" stroke-width="1" stroke-linejoin="round"/>`,
    `<rect x="3.5" y="11" width="9" height="3.5" fill="${accent}"/>`,
    shape,
  ].join("");
}

const SHAPES: Record<Motif, (a: string) => string> = {
  plain: () => "",
  braces: (a) =>
    `<path d="M6.5 6.5q-1 0-1 1v.5q0 .75-.75.75.75 0 .75.75v.5q0 1 1 1M9.5 6.5q1 0 1 1v.5q0 .75.75.75-.75 0-.75.75v.5q0 1-1 1" fill="none" stroke="${a}" stroke-width="1" stroke-linecap="round"/>`,
  bars: (a) =>
    `<path d="M5.5 6.5h5M5.5 8.25h5M5.5 10h3" stroke="${a}" stroke-width="1" stroke-linecap="round"/>`,
  angle: (a) =>
    `<path d="M7 6.5L5.25 8.25 7 10M9 6.5l1.75 1.75L9 10" fill="none" stroke="${a}" stroke-width="1" stroke-linecap="round" stroke-linejoin="round"/>`,
  dot: (a) => `<circle cx="8" cy="8.25" r="1.75" fill="${a}"/>`,
  square: (a) => `<rect x="6" y="6.25" width="4" height="4" fill="${a}"/>`,
  triangle: (a) => `<path d="M8 6.25l2.25 4h-4.5z" fill="${a}"/>`,
  diamond: (a) => `<path d="M8 6l2.25 2.25L8 10.5 5.75 8.25z" fill="${a}"/>`,
  hash: (a) =>
    `<path d="M7 6v4.5M9.25 6v4.5M5.5 7.5h5M5.5 9.25h5" stroke="${a}" stroke-width="1" stroke-linecap="round"/>`,
  lines: (a) =>
    `<path d="M5.5 6.5h5M5.5 8.25h5M5.5 10h5" stroke="${a}" stroke-width="1" stroke-linecap="round"/>`,
  image: (a) =>
    `<path d="M5.5 10l1.75-2.25L8.5 9l.9-1.1L10.5 10z" fill="${a}"/><circle cx="9.75" cy="6.75" r=".75" fill="${a}"/>`,
  lock: (a) =>
    `<rect x="6" y="8" width="4" height="2.75" fill="${a}"/><path d="M6.75 8V7a1.25 1.25 0 012.5 0v1" fill="none" stroke="${a}" stroke-width="1"/>`,
  report: (a) =>
    `<path d="M5.5 10.25V8.5M7.5 10.25V6.5M9.5 10.25v-2.5" stroke="${a}" stroke-width="1.25" stroke-linecap="round"/>`,
};

const wrap = (inner: string) =>
  `<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 16 16" fill="none">${inner}</svg>\n`;

export function fileSvg(kind: FileKind): string {
  return wrap(page(kind.accent, SHAPES[kind.motif](kind.accent)));
}

export const GENERIC_FILE = wrap(page(NEUTRAL, ""));
export const FOLDER = wrap(
  `<path d="M1.5 4.25a1 1 0 011-1h3.2l1.3 1.5h6.5a1 1 0 011 1v6.5a1 1 0 01-1 1h-11a1 1 0 01-1-1z" fill="none" stroke="${NEUTRAL}" stroke-width="1" stroke-linejoin="round"/>`,
);
export const FOLDER_OPEN = wrap(
  `<path d="M1.5 4.25a1 1 0 011-1h3.2l1.3 1.5h6.5a1 1 0 011 1v1.25" fill="none" stroke="${NEUTRAL}" stroke-width="1" stroke-linejoin="round"/><path d="M1.75 12.75l1.5-5.25h11.5l-1.5 5.25z" fill="${NEUTRAL}33" stroke="${NEUTRAL}" stroke-width="1" stroke-linejoin="round"/>`,
);

export interface FileIconTheme {
  iconDefinitions: Record<string, { iconPath: string }>;
  file: string;
  folder: string;
  folderExpanded: string;
  rootFolder: string;
  rootFolderExpanded: string;
  fileExtensions: Record<string, string>;
  fileNames: Record<string, string>;
  languageIds: Record<string, string>;
  light?: unknown;
  highContrast?: unknown;
}

export function fileIconTheme(): FileIconTheme {
  const iconDefinitions: FileIconTheme["iconDefinitions"] = {
    file: { iconPath: "./icons/files/file.svg" },
    folder: { iconPath: "./icons/files/folder.svg" },
    "folder-open": { iconPath: "./icons/files/folder-open.svg" },
  };
  const fileExtensions: Record<string, string> = {};
  const fileNames: Record<string, string> = {};
  const languageIds: Record<string, string> = {};
  for (const k of KINDS) {
    iconDefinitions[k.id] = { iconPath: `./icons/files/${k.id}.svg` };
    for (const e of k.extensions) fileExtensions[e] = k.id;
    for (const n of k.names ?? []) fileNames[n] = k.id;
    for (const l of k.languageIds ?? []) languageIds[l] = k.id;
  }
  return {
    iconDefinitions,
    file: "file",
    folder: "folder",
    folderExpanded: "folder-open",
    rootFolder: "folder",
    rootFolderExpanded: "folder-open",
    fileExtensions,
    fileNames,
    languageIds,
  };
}
