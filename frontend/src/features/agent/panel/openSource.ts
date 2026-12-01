import { createContext, useContext } from "react";

/** Opens a path of the snapshot at a line. Supplied by the workbench; absent, claims show their place as text. */
export type OpenSource = (path: string, line: number) => void;

export const OpenSourceContext = createContext<OpenSource | undefined>(
  undefined,
);

export function useOpenSource(): OpenSource | undefined {
  return useContext(OpenSourceContext);
}
