import React from "react";
import ReactDOM from "react-dom/client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { SessionBoundary } from "../workspace/SessionBoundary";
import { setShell } from "../workspace/shellPreference";
import { WorkbenchHost } from "./WorkbenchHost";

// The address may name the shell (?shell=classic leaves for the classic one); a plain visit keeps the choice.
if (new URLSearchParams(window.location.search).get("shell") === "classic") {
  setShell("classic");
  window.location.replace("/");
} else {
  setShell("vscode");
  const client = new QueryClient({
    defaultOptions: {
      queries: { retry: 1, staleTime: 5000 },
      mutations: { retry: false },
    },
  });
  ReactDOM.createRoot(document.getElementById("root")!).render(
    <React.StrictMode>
      <QueryClientProvider client={client}>
        <SessionBoundary>
          <WorkbenchHost />
        </SessionBoundary>
      </QueryClientProvider>
    </React.StrictMode>,
  );
}
