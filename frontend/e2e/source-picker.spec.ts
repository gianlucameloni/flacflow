import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { expect, test } from "./fixtures";

test("catalog groups by artist, sorts, filters, and opens multi-album selection across artists", async ({ page }) => {
  await page.goto("/#/");
  await expect(page.getByTestId("catalog-view")).toBeVisible();

  // Artist groups are shown with albums inside and no per-row Open buttons
  const groups = page.getByTestId("catalog-group");
  await expect(groups.first()).toBeVisible();
  await expect(page.getByRole("button", { name: "Apri come workspace" })).toHaveCount(0);

  // Reverse artist sort flips group order
  const firstBefore = await groups.first().getAttribute("data-group-label");
  await page.getByTestId("catalog-sort-dir").click();
  const firstAfter = await groups.first().getAttribute("data-group-label");
  expect(firstAfter).not.toBe(firstBefore);
  await page.getByTestId("catalog-sort-dir").click();

  // Format filter isolates lossy albums
  await page.getByTestId("format-filter-lossy").click();
  await expect(page.getByTestId("catalog-album").filter({ hasText: "Paper Boats" })).toBeVisible();
  await expect(page.getByTestId("catalog-album").filter({ hasText: "Spectrum" })).toHaveCount(0);
  await page.getByTestId("format-filter-all").click();

  // Select two albums from different artists -> shared sticky selection bar -> open together
  await page.getByTestId("catalog-album").filter({ hasText: "Spectrum" }).click();
  await page.getByTestId("catalog-album").filter({ hasText: "Tidal Maps" }).click();
  const bar = page.getByTestId("selection-bar");
  await expect(bar).toBeVisible();
  await expect(bar.getByTestId("open-selected")).toContainText("2");

  // Selection persists when switching to Filesystem and shows indeterminate state on parent folders
  await page.getByRole("tab", { name: "Filesystem" }).click();
  await expect(page.getByTestId("browse-source")).toBeVisible();
  await expect(page.getByTestId("fs-folder-entry").filter({ hasText: "Acquisti" })).toContainText("2 selezionati dentro");

  // Open the combined multi-artist workspace
  await bar.getByTestId("open-selected").click();
  await expect(page.getByTestId("ws-source")).toHaveText("2 cartelle selezionate");
  await expect(page.locator("tr[data-album-id]").filter({ hasText: "Spectrum" })).toBeVisible();
  await expect(page.locator("tr[data-album-id]").filter({ hasText: "Tidal Maps" })).toBeVisible();
});

test("standalone CUE/ZIP section is mutually exclusive with folder selection and triage works", async ({
  page,
  api,
  state,
}) => {
  const dir = fs.mkdtempSync(path.join(state.source, "CueSolo "));
  const image = path.join(dir, "image.flac");
  const sheet = path.join(dir, "solo.cue");
  try {
    execFileSync("ffmpeg", [
      "-loglevel",
      "error",
      "-f",
      "lavfi",
      "-i",
      "sine=frequency=440:sample_rate=44100:duration=1",
      "-ac",
      "2",
      "-sample_fmt",
      "s16",
      image,
    ]);
    fs.writeFileSync(
      sheet,
      'PERFORMER "Solo Artist"\nTITLE "Solo Cue"\nFILE "image.flac" WAVE\n  TRACK 01 AUDIO\n    TITLE "Track 1"\n    INDEX 01 00:00:00\n',
    );

    await page.goto("/#/");
    const standalone = page.getByTestId("catalog-standalone");
    await expect(standalone).toBeVisible();
    const cueRow = standalone.getByTestId("standalone-cue").filter({ hasText: "Solo Cue" });
    await expect(cueRow).toBeVisible();

    // Selecting an album folder disables standalone selection
    await page.getByTestId("catalog-album").filter({ hasText: "Spectrum" }).click();
    await expect(cueRow.locator('input[type="radio"]')).toBeDisabled();

    // Deferring the selected album hides it from active and shows it under held
    await page.getByTestId("selection-bar").getByRole("button", { name: "Rimanda" }).click();
    await expect(page.getByTestId("catalog-album").filter({ hasText: "Spectrum" })).toHaveCount(0);
    await page.getByTestId("status-filter-held").click();
    await expect(page.getByTestId("catalog-album").filter({ hasText: "Spectrum" })).toBeVisible();

    // Restore back to active
    await page.getByTestId("catalog-album").filter({ hasText: "Spectrum" }).click();
    await page.getByTestId("selection-bar").getByRole("button", { name: "Ripristina negli acquisti" }).click();
    await page.getByTestId("status-filter-active").click();
    await expect(page.getByTestId("catalog-album").filter({ hasText: "Spectrum" })).toBeVisible();

    // Now with no folder selected, the standalone CUE can be selected and opened
    await expect(cueRow.locator('input[type="radio"]')).toBeEnabled();
    await cueRow.click();
    await page.getByTestId("open-selected").click();
    await expect(page.getByTestId("cue-badge")).toBeVisible();
    await expect(page.getByRole("link", { name: "Solo Cue", exact: true })).toBeVisible();
  } finally {
    await api.closeWorkspace();
    fs.rmSync(dir, { recursive: true, force: true });
  }
});
