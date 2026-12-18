import { expect, test } from "./fixtures";

test("USB limits and independent folder art persist and apply to the selected destination", async ({ page, api }) => {
  await api.openWorkspace("Acquisti/HDtracks");
  await api.applyPipeline();
  await page.goto("/#/settings?tab=export&section=profiles");
  const usb = page.getByTestId("usb-enable-flac");
  await expect(usb).not.toBeChecked();
  await usb.check();
  await page.getByTestId("usb-max_px-flac").fill("200");
  await page.getByTestId("usb-max_kib-flac").fill("32");
  await page.getByTestId("cover-jpg-flac").check();
  await page.getByTestId("folder-cover-flac").check();
  await page.getByTestId("folder-mode-flac").selectOption("max");
  await page.getByTestId("folder-px-flac").fill("1200");
  await page.getByTestId("unsaved-save").click();
  await expect(page.getByTestId("unsaved-bar")).toHaveCount(0);
  await page.reload();
  await expect(usb).toBeChecked();
  await expect(page.getByTestId("usb-enable-mp3")).not.toBeChecked();
  await expect(page.getByTestId("usb-max_kib-flac")).toHaveValue("32");
  await expect(page.getByTestId("folder-px-flac")).toHaveValue("1200");
  await page.goto("/#/export");
  await expect(page.getByTestId("start-export")).toBeEnabled();
  await page.getByTestId("plan-rows").locator("summary").click();
  const table = page.getByTestId("plan-table");
  await table.getByTestId("plan-destination-tags").filter({ hasText: /\.flac$/ }).first().click();
  await expect(page.getByTestId("target-preview")).toContainText("200 × 200");
});

test("linked JPEG quality follows the output that needs it and survives mode changes", async ({ page }) => {
  await page.goto("/#/settings?tab=export&section=profiles");
  const mode = page.getByTestId("cover-mode-flac");
  const write = page.getByTestId("cover-jpg-flac");
  const separate = page.getByTestId("folder-cover-flac");
  const quality = page.getByTestId("jpeg-quality-flac");
  const folder = page.getByTestId("folder-artwork-flac");
  await expect(mode).toHaveValue("source");
  await expect(write).not.toBeChecked();
  await expect(quality).toHaveCount(0);

  await write.check();
  await expect(folder.getByTestId("jpeg-quality-flac")).toBeVisible();
  await quality.fill("83");
  await page.getByTestId("unsaved-save").click();
  await expect(page.getByTestId("unsaved-bar")).toHaveCount(0);
  await page.reload();
  await expect(folder.getByTestId("jpeg-quality-flac")).toHaveValue("83");

  await separate.check();
  await expect(quality).toHaveCount(0);
  await expect(page.getByTestId("folder-quality-flac")).toHaveValue("95");
  await mode.selectOption("max");
  await expect(quality).toHaveValue("83");
  await expect(folder.getByTestId("jpeg-quality-flac")).toHaveCount(0);
  await separate.uncheck();
  await expect(quality).toHaveCount(1);
  await mode.selectOption("source");
  await expect(folder.getByTestId("jpeg-quality-flac")).toHaveValue("83");
  await write.uncheck();
  await expect(quality).toHaveCount(0);
});

test("profile folder and Browse fit the tablet viewport", async ({ page }) => {
  await page.setViewportSize({ width: 768, height: 844 });
  await page.goto("/#/settings?tab=export&section=profiles");
  await expect(page.getByTestId("pick-base-flac")).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(768);
});
