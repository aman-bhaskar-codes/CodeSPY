import * as monaco from "monaco-editor";

/**
 * In the workbench build the React views that embed a Monaco editor (the agent's diff review, the file
 * editor) must use the workbench's own Monaco and theme, not the standalone setup the old shell used.
 * The build aliases `features/editor/monacoSetup` to this file; `monaco-editor` itself is aliased to the
 * workbench's editor API.
 */
export const THEME = "vs";
export function setupMonaco(): typeof monaco {
  return monaco;
}
