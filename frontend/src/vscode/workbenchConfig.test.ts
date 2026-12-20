import { describe, expect, it } from "vitest";
import {
  configurationDefaults,
  remoteConfigurationDefaults,
} from "./workbenchConfig";

describe("what the product fixes for everyone", () => {
  it("keeps data files the app writes out of the Explorer, and hides nothing that is source", () => {
    const hidden = Object.keys(
      configurationDefaults["files.exclude"] as Record<string, boolean>,
    );
    expect(hidden).toEqual(
      expect.arrayContaining(["**/*.db", "**/*.sqlite", "**/__pycache__"]),
    );
    for (const source of ["**/*.py", "**/*.ts", "**/*.md", "**/*.json"])
      expect(hidden).not.toContain(source);
  });

  it("lists a newly opened port without a pop-up in a dev environment", () => {
    expect(remoteConfigurationDefaults["remote.portsAttributes"]).toEqual({
      "*": { onAutoForward: "silent" },
    });
  });
});
