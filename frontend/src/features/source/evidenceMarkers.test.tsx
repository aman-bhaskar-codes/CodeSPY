import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { api } from "../../api/client";
import type { EvidenceClaim } from "../agent/protocol";
import { markersOf } from "../agent/panel/markers";
import { emptyView } from "../agent/state/viewModel";
import { useEvidenceMarkers } from "./evidenceMarkers";
import { SourceEditor } from "./SourceEditor";
import { SourceTable } from "./SourceTable";
import { useOpenFiles } from "./useOpenFiles";

beforeEach(() => {
  useOpenFiles.getState().reset();
  useEvidenceMarkers.getState().set([]);
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const claim = (
  id: string,
  verifier?: "verified" | "contradicted",
): EvidenceClaim => ({
  claim_id: id,
  kind: "observation" as const,
  text: `claim ${id}`,
  verifier,
  provenance: [
    {
      kind: "source_range" as const,
      path: "app/auth.py",
      start_line: 2,
      end_line: 3,
    },
    { kind: "tool_result" as const, tool_call_id: "t" },
  ],
});

it("turns claims that cite source into markers, one per cited place, with their verdict", () => {
  const view = {
    ...emptyView("s"),
    claims: {
      a: claim("a", "verified"),
      b: claim("b"),
      c: claim("c", "contradicted"),
    },
  };
  const markers = markersOf(view);
  expect(markers.map((m) => [m.claimId, m.line, m.verdict])).toEqual([
    ["a", 2, "verified"],
    ["b", 2, "unverified"],
    ["c", 2, "contradicted"],
  ]);
  expect(markersOf(undefined)).toEqual([]);
});

it("the plain gutter shows each claim's verdict as a mark and as words", () => {
  render(
    <SourceTable
      path="app/auth.py"
      text={"one\ntwo\nthree\n"}
      markers={[
        {
          claimId: "a",
          path: "app/auth.py",
          line: 2,
          verdict: "contradicted",
          text: "bad",
        },
      ]}
    />,
  );
  expect(screen.getByText("✕")).toBeInTheDocument();
  expect(screen.getByText(/agent claim, contradicted/)).toBeInTheDocument();
});

it("the editor lists the claims about the open file and jumps to their line", async () => {
  useOpenFiles.getState().open({ fileId: "f1", path: "app/auth.py" });
  useEvidenceMarkers
    .getState()
    .set(
      markersOf({ ...emptyView("s"), claims: { a: claim("a", "verified") } }),
    );
  vi.spyOn(api, "sourceView").mockResolvedValue({
    content_text: "one\ntwo\nthree\n",
    representation: "model_safe",
    policy_version: "v1",
    content_sha256: "a".repeat(64),
    is_omitted: false,
  } as never);
  render(
    <QueryClientProvider client={new QueryClient()}>
      <SourceEditor repositoryId="r" snapshotId="s" />
    </QueryClientProvider>,
  );
  const list = await screen.findByRole("list", {
    name: "Agent claims about this file",
  });
  expect(list).toHaveTextContent("line 2, verified");
  fireEvent.click(screen.getByRole("button", { name: "claim a" }));
  expect(useOpenFiles.getState().reveal).toMatchObject({
    fileId: "f1",
    line: 2,
  });
});

it("claims about other files do not show", async () => {
  useOpenFiles.getState().open({ fileId: "f1", path: "other.py" });
  useEvidenceMarkers
    .getState()
    .set(markersOf({ ...emptyView("s"), claims: { a: claim("a") } }));
  vi.spyOn(api, "sourceView").mockResolvedValue({
    content_text: "x\n",
    representation: "model_safe",
    policy_version: "v1",
    content_sha256: "a".repeat(64),
    is_omitted: false,
  } as never);
  render(
    <QueryClientProvider client={new QueryClient()}>
      <SourceEditor repositoryId="r" snapshotId="s" />
    </QueryClientProvider>,
  );
  await screen.findByRole("region", { name: "Source of other.py" });
  expect(
    screen.queryByRole("list", { name: /Agent claims/ }),
  ).not.toBeInTheDocument();
});
