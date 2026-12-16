import { expect, test } from "./fixtures";

test("Run pipeline: the wheel scrolls the list of changes, not the page underneath", async ({ page, api }) => {
  await page.setViewportSize({ width: 1280, height: 420 });
  await api.openWorkspace("Acquisti/2026-12 OTOTOY");
  await page.goto("/#/");
  await page.getByTestId("workspace-guide-menu").click();
  await page.getByTestId("run-pipeline").click();
  const body = page.locator("dialog[open] [data-dialog-body]");
  await expect(body).toBeVisible();
  await expect(page.locator("dialog[open]").getByRole("button", { name: "Applica" })).toBeEnabled({ timeout: 30_000 });
  // the page underneath is locked while the dialog is open
  await expect(page.locator("html")).toHaveCSS("overflow", "hidden");
  const overflows = await body.evaluate((el) => el.scrollHeight > el.clientHeight + 4);
  test.skip(!overflows, "the preview fits the dialog: nothing to scroll");
  const pageY = await page.evaluate(() => window.scrollY);
  const box = (await body.boundingBox())!;
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
  await page.mouse.wheel(0, 400);
  await expect.poll(() => body.evaluate((el) => el.scrollTop)).toBeGreaterThan(0);
  expect(await page.evaluate(() => window.scrollY)).toBe(pageY);
  await page.keyboard.press("Escape");
  await expect(page.locator("html")).not.toHaveCSS("overflow", "hidden");
});
