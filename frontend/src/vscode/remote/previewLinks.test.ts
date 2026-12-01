import { URI } from "@codingame/monaco-vscode-api/vscode/vs/base/common/uri";
import { describe, expect, it } from "vitest";
import { forwardedPort, portsProvider, previewResolver } from "./previewLinks";

describe("forwarded ports", () => {
  it("recognises loopback dev servers and nothing else", () => {
    expect(forwardedPort(URI.parse("http://localhost:3000/x"))).toBe(3000);
    expect(forwardedPort(URI.parse("https://127.0.0.1:8443"))).toBe(8443);
    expect(forwardedPort(URI.parse("http://0.0.0.0:5173"))).toBe(5173);
    expect(forwardedPort(URI.parse("http://example.com:3000"))).toBeNull();
    expect(forwardedPort(URI.parse("http://localhost"))).toBeNull();
    expect(forwardedPort(URI.parse("http://localhost:80"))).toBeNull();
    expect(forwardedPort(URI.parse("file:///tmp/x"))).toBeNull();
  });
});

describe("preview resolver", () => {
  it("swaps a loopback port for the site's stable open address, with no credential in it", async () => {
    const resolve = previewResolver("s1", "http://127.0.0.1:5173");
    const out = await resolve(URI.parse("http://localhost:3000/a/b?x=1"));
    const url = new URL(out.toString(true));
    expect(url.origin).toBe("http://127.0.0.1:5173");
    expect(url.pathname).toBe("/api/v1/agent-sessions/s1/ports/3000/open/a/b");
    expect(url.search).toBe("?x=1");
    expect(out.toString(true)).not.toMatch(/code=/);
  });

  it("leaves other addresses alone", async () => {
    const resolve = previewResolver("s1", "http://h");
    const other = URI.parse("https://example.com/docs");
    expect(await resolve(other)).toBe(other);
    const privileged = URI.parse("http://localhost:80/");
    expect(await resolve(privileged)).toBe(privileged);
  });
});

describe("ports provider", () => {
  it("offers only user ports and forwards them as private local-looking addresses", async () => {
    const provider = portsProvider();
    expect(await provider.showPortCandidate?.("127.0.0.1", 3000, "node")).toBe(
      true,
    );
    expect(await provider.showPortCandidate?.("0.0.0.0", 22, "sshd")).toBe(
      false,
    );
    const tunnel = await provider.tunnelFactory?.(
      { remoteAddress: { host: "localhost", port: 3000 } },
      {} as never,
    );
    expect(tunnel?.localAddress).toBe("localhost:3000");
    expect(tunnel?.privacy).toBe("private");
    expect(provider.features?.public).toBe(false);
  });
});
