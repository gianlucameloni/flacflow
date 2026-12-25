import { type Api, expect, test } from "./fixtures";

async function waitForIntegrity(api: Api) {
  await expect.poll(async () => {
    const status = await api.json<{ running: boolean; summary: { pending: number; running: number } }>("get", "/api/integrity");
    return !status.running && status.summary.pending === 0 && status.summary.running === 0;
  }).toBe(true);
}

test("reopening Export and Cleanup retrieves the same server previews", async ({ api, context }) => {
  const page = await context.newPage();
  await api.openWorkspace("Acquisti/HDtracks");
  await api.applyPipeline();
  await waitForIntegrity(api);
  const reuse: string[] = [];
  context.on("response", response => {
    if (/\/api\/export\/(plan$|runs\/\d+\/cleanup\?)/.test(response.url())) {
      reuse.push(response.headers()["x-preview-reused"] ?? "missing");
    }
  });
  await page.goto("/#/export");
  await expect(page.getByTestId("start-export")).toBeEnabled();
  await page.reload();
  await page.getByTestId("start-export").click();
  await page.getByTestId("cleanup-open").click();
  await expect(page.getByTestId("cleanup-run")).toBeVisible();
  const url = page.url();
  await page.close();
  const reopened = await context.newPage();
  await reopened.goto(url);
  await expect(reopened.getByTestId("cleanup-run")).toBeVisible();
  expect(reuse).toEqual(["0", "1", "0", "1"]);
});

test.describe("phone reconnect", () => {
  test.use({ viewport: { width: 390, height: 844 }, hasTouch: true });

  test("a lost response reconnects and manual checks still start fresh", async ({ api, page }) => {
    await api.openWorkspace("Acquisti/HDtracks");
    await api.applyPipeline();
    await waitForIntegrity(api);
    for (const url of ["**/api/export/plan", "**/cleanup?include_unverified=*"]) {
      await page.route(url, async route => {
        const response = await route.fetch();
        expect(response.headers()["x-preview-reused"]).toBe("0");
        await route.abort("connectionreset");
      }, { times: 1 });
    }
    const plan = page.waitForResponse("**/api/export/plan");
    await page.goto("/#/export");
    expect((await plan).headers()["x-preview-reused"]).toBe("1");
    const freshPlan = page.waitForResponse("**/api/export/plan");
    await page.getByTestId("recompute").tap();
    expect((await freshPlan).headers()["x-preview-reused"]).toBe("0");
    await page.getByTestId("start-export").tap();
    const cleanup = page.waitForResponse("**/cleanup?include_unverified=*");
    await page.getByTestId("cleanup-open").tap();
    expect((await cleanup).headers()["x-preview-reused"]).toBe("1");
    const freshCleanup = page.waitForResponse("**/cleanup?include_unverified=*");
    await page.getByTestId("cleanup-recheck").press("Enter");
    expect((await freshCleanup).headers()["x-preview-reused"]).toBe("0");
    await expect(page.getByTestId("cleanup-run")).toBeVisible();
  });
});

test("reopening a partial export keeps the same albums", async ({ api, page }) => {
  await api.openWorkspace("Acquisti");
  await api.applyPipeline();
  await waitForIntegrity(api);
  await page.goto("/#/export");
  const rows = page.getByTestId("export-album-row");
  await page.getByTestId("export-step-1").getByRole("button", { name: "Nessuno", exact: true }).click();
  const plan = page.waitForResponse("**/api/export/plan");
  await rows.filter({ hasText: "Spectrum" }).getByRole("checkbox").check();
  const original = await plan;
  // Simulate a return the next morning without changing the server's clock.
  await page.addInitScript(() => {
    const key = "flacflow.preview.export";
    const saved = JSON.parse(localStorage.getItem(key) ?? "null");
    if (saved) localStorage.setItem(key, JSON.stringify({ ...saved, savedAt: Date.now() - 12 * 3600000 }));
  });
  const resumed = page.waitForResponse("**/api/export/plan");
  await page.reload();
  const response = await resumed;
  expect(response.request().postDataJSON().album_ids).toEqual(original.request().postDataJSON().album_ids);
  expect(response.headers()["x-preview-reused"]).toBe("1");
  await expect(rows.getByRole("checkbox", { checked: true })).toHaveCount(1);
});
