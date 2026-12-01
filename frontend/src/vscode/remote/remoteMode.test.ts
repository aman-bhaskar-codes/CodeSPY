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
