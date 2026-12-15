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
