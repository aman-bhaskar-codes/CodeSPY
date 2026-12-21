/**
 * Which workbench the person uses: the VS Code workbench (the default) or the classic React shell. A harmless preference:
 * `?shell=vscode` or `?shell=classic` in the address sets it, and it is remembered in this browser.
 */
export type Shell = "classic" | "vscode";

export const SHELL_KEY = "codespy.shell";
export const WORKBENCH_PATH = "/vscode.html";
export const CLASSIC_PATH = "/";

function valid(value: string | null | undefined): Shell | null {
  return value === "classic" || value === "vscode" ? value : null;
}

export function readShell(
  search: string = window.location.search,
  storage: Pick<Storage, "getItem" | "setItem"> | null = safeStorage(),
): Shell {
  const asked = valid(new URLSearchParams(search).get("shell"));
  if (asked) {
    try {
      storage?.setItem(SHELL_KEY, asked);
    } catch {
      /* the choice simply is not remembered */
    }
    return asked;
  }
  try {
    return valid(storage?.getItem(SHELL_KEY)) ?? "vscode";
  } catch {
    return "vscode";
  }
}

export function setShell(shell: Shell): void {
  try {
    window.localStorage.setItem(SHELL_KEY, shell);
  } catch {
    /* not remembered */
  }
}

function safeStorage(): Storage | null {
  try {
    return window.localStorage;
  } catch {
    return null;
  }
}
