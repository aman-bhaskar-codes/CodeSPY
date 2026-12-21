import { URI } from "@codingame/monaco-vscode-api/vscode/vs/base/common/uri";
import { describe, expect, it, vi } from "vitest";
import { fetchRemoteState, remoteOptions } from "./remoteMode";

const reply = (status: number, body: unknown) =>
  vi.fn(async () => new Response(JSON.stringify(body), { status }));

describe("dev environment state", () => {
  it("is ready only when the server says so", async () => {
    expect(await fetchRemoteState("s1", reply(200, { state: "ready" }))).toBe(
      "ready",
    );
    expect(
      await fetchRemoteState("s1", reply(200, { state: "unavailable" })),
    ).toBe("unavailable");
    expect(await fetchRemoteState("s1", reply(200, { state: 1 }))).toBe(
      "unavailable",
    );
  });

  it("is unavailable on an error, an unreadable reply or a network failure, and starting when there is no answer in time", async () => {
    expect(await fetchRemoteState("s1", reply(404, {}))).toBe("unavailable");
    expect(
      await fetchRemoteState(
        "s1",
        vi.fn(async () => new Response("nope")),
      ),
    ).toBe("unavailable");
    expect(
      await fetchRemoteState(
        "s1",
        vi.fn(async () => {
          throw new Error("down");
        }),
      ),
    ).toBe("unavailable");
    const hang = ((_: unknown, init?: RequestInit) =>
      new Promise((_resolve, reject) =>
        init?.signal?.addEventListener("abort", () =>
          reject(new Error("aborted")),
        ),
      )) as unknown as typeof fetch;
    expect(await fetchRemoteState("s1", hang, 20)).toBe("starting");
  });

  it("asks the session's own status address", async () => {
    const f = reply(200, { state: "ready" });
    await fetchRemoteState("a b", f);
    expect((f.mock.calls[0] as unknown[])[0]).toBe(
      "/api/v1/agent-sessions/a%20b/remote-status",
    );
  });
});

describe("remote options", () => {
  it("hand the workbench a placeholder token, never a real one", () => {
    const options = remoteOptions("s1", "http://127.0.0.1:5173");
    expect(options.connectionToken).toBe("via-gateway");
    expect(options.remoteAuthority).toBe("codespy-dev");
    expect(typeof options.webSocketFactory?.create).toBe("function");
  });
});

it("loads the session's remote resources through the workbench origin", () => {
  const serve = remoteOptions(
    "s1",
    "https://example.test:8443",
  ).resourceUriProvider!;
  const icon = URI.from({
    scheme: "vscode-remote",
    authority: "codespy-dev",
    path: "/extensions/icon & logo.png",
    query: "tkn=ignore-this",
  });
  const mapped = new URL(serve(icon).toString(true));
  expect(mapped.origin).toBe("https://example.test:8443");
  expect(mapped.pathname).toMatch(
    /^\/api\/v1\/agent-sessions\/s1\/remote\/[^/]+\/vscode-remote-resource$/,
  );
  expect(mapped.searchParams.get("path")).toBe(icon.path);
  expect(mapped.searchParams.has("tkn")).toBe(false);
  const unrelated = icon.with({ authority: "different-host" });
  expect(serve(unrelated)).toBe(unrelated);
});
