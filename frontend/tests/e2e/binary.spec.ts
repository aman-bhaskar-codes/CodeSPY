import { expect, test } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";

const repo = "00000000-0000-0000-0000-000000000001";
const snap = "00000000-0000-0000-0000-000000000002";
const file = "00000000-0000-0000-0000-000000000003";
const bundle = "00000000-0000-0000-0000-000000000004";
const hash = "a".repeat(64);

const summary = { path: "bin/tool", format: "elf", architecture: "x86_64" };

for (const width of [390, 1280]) {
  test(`binary analysis with hex view and bundles at ${width}px with mocked HTTP`, async ({
    page,
  }) => {
    await page.setViewportSize({ width, height: 900 });
    await page.route("**/api/v1/**", async (route) => {
      const path = new URL(route.request().url()).pathname;
      const json = (value: unknown) => route.fulfill({ json: value });
      if (path.endsWith("/session"))
        return json({
          principal_id: "principal",
          csrf_token: "synthetic-csrf",
          auth_backend: "local_fixture",
        });
      if (path.endsWith("/repositories"))
        return json({
          items: [
            {
              id: repo,
              org_id: "org",
              display_name: "Fixture",
              source_kind: "archive",
            },
          ],
          next_cursor: null,
        });
      if (path.endsWith("/binary-facts"))
        return json({
          run_id: repo,
          snapshot_id: snap,
          files: 1,
          formats: { elf: 1 },
          sections: 1,
          symbols: 0,
          imports: 0,
          exports: 0,
          strings: 0,
        });
      if (path.endsWith("/binary-facts/files"))
        return json({
          run_id: repo,
          items: [
            {
              file_id: file,
              ...summary,
              status: "parsed",
              facts_sha256: hash,
              sections: 1,
              symbols: 0,
              imports: 0,
              exports: 0,
              strings: 0,
            },
          ],
        });
      if (path.endsWith(`/binary-facts/files/${file}`))
        return json({
          run_id: repo,
          summary: {
            file_id: file,
            ...summary,
            status: "parsed",
            facts_sha256: hash,
            sections: 1,
            symbols: 0,
            imports: 0,
            exports: 0,
            strings: 0,
          },
          size: 32,
          bits: 64,
          little_endian: true,
          toolchain: "lief capstone",
          counts: { sections: 1 },
        });
      if (path.endsWith(`/binary-facts/files/${file}/bytes`)) {
        return json({
          file_id: file,
          path: "bin/tool",
          sha256: hash,
          total_size: 32,
          offset: 0,
          length: 32,
          next_offset: null,
          segments: [
            {
              offset: 0,
              length: 4,
              kind: "header",
              section: null,
              hex: "7f454c46",
            },
            { offset: 4, length: 24, kind: "masked", section: null, hex: null },
            {
              offset: 28,
              length: 4,
              kind: "code",
              section: ".text",
              hex: "90909090",
            },
          ],
        });
      }
      if (path.includes(`/binary-facts/files/${file}/`))
        return json({
          run_id: repo,
          file_id: file,
          part: "sections",
          total: 1,
          items: [
            {
              name: ".text",
              region: { file_offset: 28, length: 4 },
              flags: ["code"],
              virtual_size: 4,
              entropy: 1.5,
            },
          ],
          next_offset: null,
        });
      if (path.endsWith("/bundle-facts"))
        return json({
          run_id: repo,
          items: [{ file_id: bundle, path: "dist/app.js", bundler: "webpack" }],
        });
      if (path.endsWith(`/bundle-facts/files/${bundle}`))
        return json({
          file_id: bundle,
          path: "dist/app.js",
          sha256: hash,
          size: 100,
          line_count: 2,
          minified: false,
          bundler: "webpack",
          bundler_region: { file_offset: 4, length: 7 },
          truncated: false,
          source_map: { kind: "none" },
          capabilities: [
            {
              name: "network_fetch",
              count: 1,
              region: { file_offset: 20, length: 5 },
            },
          ],
          hosts: [
            {
              host: "api.example.com",
              count: 1,
              region: { file_offset: 40, length: 15 },
            },
          ],
        });
      return route.fulfill({ status: 404, json: { code: "not_found" } });
    });
    await page.goto(`/?repository=${repo}&snapshot=${snap}#binary-title`);
    await expect(
      page.getByRole("heading", { name: "Binary analysis" }),
    ).toBeVisible();
    await expect(page.getByText("1 binary files")).toBeVisible();

    await page.getByRole("button", { name: "Show hex view" }).click();
    const dump = page.getByRole("table", { name: "Hex dump" });
    await expect(dump).toContainText("7f 45 4c 46");
    await expect(dump).toContainText("•• ••");
    await expect(dump).toContainText("90 90 90 90");

    const panel = page.getByRole("region", { name: "JavaScript bundles" });
    await expect(panel).toContainText("Bundler webpack");
    await expect(
      panel.getByRole("table", { name: "Host names" }),
    ).toContainText("api.example.com");

    const audit = await new AxeBuilder({ page })
      .include("#binary-analysis")
      .withTags(["wcag2a", "wcag2aa"])
      .analyze();
    expect(audit.violations).toEqual([]);
    expect(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= window.innerWidth,
      ),
    ).toBeTruthy();
  });
}
