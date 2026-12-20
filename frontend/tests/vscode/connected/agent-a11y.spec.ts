import { createRequire } from "node:module";
import { expect, test, type Page } from "@playwright/test";
import { openWorkbench, runAgentScript } from "./support";

const axePath = createRequire(import.meta.url).resolve("axe-core/axe.min.js");

/** Runs axe on one region of the workbench and returns what it found, one line each. */
async function violations(page: Page, selector: string): Promise<string[]> {
  await page.addScriptTag({ path: axePath });
  return page.evaluate(async (scope) => {
    const axe = (
      window as unknown as {
        axe: {
          run: (
            context: string,
            options: object,
          ) => Promise<{
            violations: { id: string; nodes: { target: unknown[] }[] }[];
          }>;
        };
      }
    ).axe;
    const result = await axe.run(scope, {
      runOnly: ["wcag2a", "wcag2aa", "wcag21aa", "best-practice"],
      rules: { region: { enabled: false } },
    });
    return result.violations.map(
      (v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).join(" | ")}`,
    );
  }, selector);
}

for (const [name, width, height] of [
  ["1280 px", 1280, 900],
  ["390 px", 390, 844],
] as const) {
  test(`the agent panel and the sessions manager have no accessibility violations at ${name}`, async ({
    page,
    context,
    baseURL,
  }) => {
    await page.setViewportSize({ width, height });
    await openWorkbench(page, context, baseURL!);
    await runAgentScript(page);
    const panel = '[aria-label="Agent conversation"]';
    await expect(page.locator(panel)).toBeVisible();
    expect(await violations(page, panel)).toEqual([]);
    if (width >= 1000) {
      await page.getByRole("tab", { name: /Agent Sessions/ }).click();
      await expect(
        page.getByRole("status").filter({ hasText: "need" }),
      ).toBeVisible();
      await page
        .getByRole("status")
        .filter({ hasText: "need" })
        .evaluate((el) =>
          el.parentElement!.parentElement!.setAttribute("data-axe-scope", ""),
        );
      expect(await violations(page, "[data-axe-scope]")).toEqual([]);
    }
  });
}
