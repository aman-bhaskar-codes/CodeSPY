import { describe, expect, it } from "vitest";
import { gatewayUrl } from "./gatewaySocket";

describe("gateway address", () => {
  const sid = "11111111-2222-3333-4444-555555555555";

  it("moves the server connection onto the session gateway of this site", () => {
    expect(
      gatewayUrl(
        "ws://remote.local:9/stable-abc1234/?reconnectionToken=r&reconnection=false",
        sid,
        "https://app.example",
      ),
    ).toBe(
      `wss://app.example/api/v1/agent-sessions/${sid}/remote/stable-abc1234/?reconnectionToken=r&reconnection=false`,
    );
  });

  it("gives a bare version path the trailing slash the gateway route needs", () => {
    expect(gatewayUrl("ws://x/stable-abc1234?a=1", sid, "http://h")).toBe(
      `ws://h/api/v1/agent-sessions/${sid}/remote/stable-abc1234/?a=1`,
    );
  });

  it("uses ws on a plain http origin and drops any token the workbench holds", () => {
    const rewritten = gatewayUrl(
      "ws://x/stable-abc1234/?tkn=SECRET&a=1",
      sid,
      "http://127.0.0.1:5173",
    );
    expect(rewritten.startsWith("ws://127.0.0.1:5173/api/v1/")).toBe(true);
    expect(rewritten).not.toContain("tkn");
    expect(rewritten).not.toContain("SECRET");
    expect(rewritten).toContain("a=1");
  });
});
