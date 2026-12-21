import "@testing-library/jest-dom/vitest";
import { cleanup, render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "../../api/client";
import type {
  BundleFactsV1,
  BundleListV1,
} from "../../api/generated/types.gen";
import { BundlePanel } from "./BundlePanel";

const id = "10000000-0000-4000-8000-000000000001";
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

function renderIt() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <BundlePanel repositoryId={id} snapshotId={id} />
    </QueryClientProvider>,
  );
}

const list = {
  run_id: id,
  items: [{ file_id: id, path: "dist/app.js", bundler: "webpack" }],
} as BundleListV1;
const facts = {
  file_id: id,
  path: "dist/app.js",
  sha256: "a".repeat(64),
  size: 900,
  line_count: 3,
  minified: true,
  bundler: "webpack",
  bundler_region: { file_offset: 10, length: 8 },
  truncated: true,
  source_map: { kind: "external", reference: "app.js.map" },
  capabilities: [
    { name: "network_fetch", count: 2, region: { file_offset: 40, length: 5 } },
  ],
  hosts: [
    {
      host: "api.example.com",
      count: 1,
      region: { file_offset: 60, length: 15 },
    },
  ],
} as BundleFactsV1;

describe("BundlePanel", () => {
  it("shows bundler, source map state, capability hints and hosts with regions", async () => {
    vi.spyOn(api, "bundleList").mockResolvedValue(list);
    vi.spyOn(api, "bundleFacts").mockResolvedValue(facts);
    renderIt();
    expect(await screen.findByText(/Bundler webpack/)).toHaveTextContent(
      "0xa+8",
    );
    expect(screen.getByText(/never fetched/)).toBeInTheDocument();
    expect(screen.getByText(/lists were capped/)).toBeInTheDocument();
    expect(
      screen.getByRole("table", { name: "Capability hints" }),
    ).toHaveTextContent("0x28+5");
    expect(screen.getByRole("table", { name: "Host names" })).toHaveTextContent(
      "api.example.com",
    );
  });

  it("renders nothing when the snapshot has no bundles", async () => {
    const spy = vi
      .spyOn(api, "bundleList")
      .mockResolvedValue({ run_id: id, items: [] });
    const { container } = renderIt();
    await vi.waitFor(() => expect(spy).toHaveBeenCalled());
    expect(container).toBeEmptyDOMElement();
  });
});
