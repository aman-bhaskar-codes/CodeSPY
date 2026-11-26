// A page for browser tests only: it mounts the real editor on generated text, with no backend.
import { createRoot } from "react-dom/client";
import { useState } from "react";
import { CodeEditor } from "../../src/features/editor/CodeEditor";

function makeText(lines: number): string {
  const body = Array.from(
    { length: lines },
    (_, i) => `export const value_${i + 1} = ${i + 1}; // line ${i + 1}`,
  );
  return [`// opened with ${lines} lines`, ...body].join("\n");
}

declare global {
  interface Window {
    __openLines: (lines: number) => Promise<number>;
  }
}

function Harness() {
  const [lines, setLines] = useState(20);
  window.__openLines = (count: number) =>
    new Promise<number>((resolve) => {
      const started = performance.now();
      setLines(count);
      const check = () => {
        const last = `opened with ${count} lines`;
        // Monaco renders spaces as no-break spaces.
        const rendered = (
          document.querySelector(".monaco-editor .view-lines")?.textContent ??
          ""
        ).replaceAll("\u00a0", " ");
        if (
          rendered.includes(last) &&
          document.querySelectorAll(".view-line").length > 0
        )
          resolve(performance.now() - started);
        else requestAnimationFrame(check);
      };
      requestAnimationFrame(check);
    });
  return <CodeEditor path="src/big.ts" text={makeText(lines)} />;
}

createRoot(document.getElementById("root")!).render(<Harness />);
