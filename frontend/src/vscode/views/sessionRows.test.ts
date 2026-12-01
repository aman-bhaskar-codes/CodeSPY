import { describe, expect, it } from "vitest";
import { ago, dollars, toRows } from "./sessionRows";

const now = Date.parse("2026-11-30T12:00:00Z");
const s = (id: string, status: string, updated: string, extra = {}) => ({
  id,
  status,
  mode: "act" as const,
  title: "",
  updated_at: updated,
  cost_micros_settled: 1_234_000,
  repository_id: "r1",
  snapshot_id: "n1",
  ...extra,
});

describe("session rows", () => {
  it("formats cost and age", () => {
    expect(dollars(1_234_000)).toBe("$1.23");
    expect(ago("2026-11-30T11:59:40Z", now)).toBe("just now");
    expect(ago("2026-11-30T11:30:00Z", now)).toBe("30 min ago");
    expect(ago("2026-11-30T09:00:00Z", now)).toBe("3 h ago");
    expect(ago("2026-11-27T12:00:00Z", now)).toBe("3 d ago");
    expect(ago("nonsense", now)).toBe("");
  });

  it("puts sessions waiting on the person first, then newest first, and names untitled ones", () => {
    const rows = toRows(
      [
        s("aaaaaaaa-1", "completed", "2026-11-30T11:00:00Z", {
          title: "Fix tokens",
        }),
        s("bbbbbbbb-2", "running", "2026-11-30T11:50:00Z"),
        s("cccccccc-3", "waiting_approval", "2026-11-29T10:00:00Z"),
      ],
      now,
    );
    expect(rows.map((r) => r.id)).toEqual([
      "cccccccc-3",
      "bbbbbbbb-2",
      "aaaaaaaa-1",
    ]);
    expect(rows.map((r) => r.badge)).toEqual([
      "needs approval",
      "running",
      "stopped",
    ]);
    expect(rows[1].title).toBe("Session bbbbbbbb");
    expect(rows[2].title).toBe("Fix tokens");
    expect(rows[0].detail).toBe("Act · $1.23 · 1 d ago");
  });

  it("can open a session only when the server named its repository and snapshot", () => {
    const [withTarget] = toRows([s("x", "idle", "2026-11-30T11:00:00Z")], now);
    expect(withTarget.target).toEqual({
      sessionId: "x",
      repositoryId: "r1",
      snapshotId: "n1",
    });
    const [without] = toRows(
      [s("y", "idle", "2026-11-30T11:00:00Z", { repository_id: undefined })],
      now,
    );
    expect(without.target).toBeNull();
    expect(
      toRows([s("z", "mystery", "2026-11-30T11:00:00Z")], now)[0].badge,
    ).toBe("idle");
  });
});
