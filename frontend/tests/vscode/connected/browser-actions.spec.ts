import { execFileSync } from "node:child_process";
import { expect, test } from "@playwright/test";
import { openWorkbench, showAgent } from "./support";

const browserContainers = () =>
  execFileSync(
    "docker",
    ["ps", "-q", "--filter", "label=codespy.preview.actions=1"],
    {
      encoding: "utf8",
    },
  )
    .trim()
    .split(/s+/)
    .filter(Boolean);

test("agent previews can interact, capture evidence, and stop without network access", async ({
  page,
  context,
  baseURL,
}) => {
  test.skip(
    process.env.CODESPY_BROWSER_ACTIONS_E2E !== "1",
    "needs an isolated browser fixture",
  );
  const opened = await openWorkbench(page, context, baseURL!);
  const container = `codespy-dev-${opened.sessionId}`;
  const marker = execFileSync(
    "docker",
    [
      "inspect",
      "--format",
      '{{index .Config.Labels "codespy.sandbox.marker"}}',
      container,
    ],
    { encoding: "utf8" },
  ).trim();
  expect(marker).toBe(process.env.CODESPY_ROUTING_FIXTURE_MARKER);
  execFileSync("docker", [
    "exec",
    "-d",
    container,
    "python3",
    "-m",
    "http.server",
    "3000",
    "--bind",
    "127.0.0.1",
    "--directory",
    "/workspace",
  ]);
  const composer = await showAgent(page);
  const send = async (prompt: string) => {
    await composer.fill(prompt);
    await page.getByRole("button", { name: "Send" }).click();
  };
  const initial = browserContainers();

  await send(
    "Check the preview on port 3000 with the tracker interaction fixture",
  );
  const approve = page.getByRole("button", { name: "Allow once" });
  await expect(approve).toBeVisible({ timeout: 20_000 });
  expect(browserContainers()).toEqual(initial);
  await approve.click();
  await expect(
    page
      .getByText(/Completed 10 browser actions.*Blocked requests: [1-9]/)
      .first(),
  ).toBeVisible({ timeout: 45_000 });
  await expect(
    page
      .getByText("Browser evidence confirmed the open task after reload.")
      .first(),
  ).toBeVisible();
  expect(browserContainers()).toEqual(initial);

  await send("Check the preview on port 3000 with the Stop fixture");
  await approve.click();
  let started: string[] = [];
  await expect
    .poll(
      () => {
        started = browserContainers().filter((id) => !initial.includes(id));
        return started.length;
      },
      { intervals: [50, 100], timeout: 15_000 },
    )
    .toBe(1);
  const config = JSON.parse(
    execFileSync(
      "docker",
      ["inspect", "--format", "{{json .HostConfig}}", started[0]],
      { encoding: "utf8" },
    ),
  );
  expect(config.NetworkMode).toBe("none");
  expect(config.ReadonlyRootfs).toBe(true);
  expect(config.Privileged).toBe(false);
  expect(config.CapDrop).toContain("ALL");
  expect(config.Binds ?? []).toEqual([]);
  await page.getByRole("button", { name: "Stop", exact: true }).click();
  await expect
    .poll(() => browserContainers().filter((id) => started.includes(id)))
    .toEqual([]);
  await expect
    .poll(async () => {
      const result = await context.request.get(
        `/api/v1/agent-sessions/${opened.sessionId}/state`,
      );
      return (await result.json()).status;
    })
    .toBe("interrupted");
});
