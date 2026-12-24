import { expect, test } from "./fixtures";
import { checkMobileThemes } from "./mobileThemes";

test.use({ locale: "en-US", hasTouch: true, viewport: { width: 1440, height: 900 } });

test("recent plays label the source and only show measured listening data", async ({ page }) => {
  await page.route("**/api/library/listening/options?*", r => r.fulfill({
    json: { enabled: true, started_at: 1, retention_days: 0, excluded_devices: [] },
  }));
  await page.route("**/api/library/listening?*", async r => {
    const response = await r.fetch();
    const item = { artist: "Künstler", album: "Études", duration: 143,
      album_id: 1, played_at: Date.UTC(2026, 0, 3, 10, 30), available: false };
    const history = [
      { ...item, id: "client-123", source: "subsonic", source_format: "MP3", track_id: 1, title: "Opening", seconds: null, coverage: null },
      { ...item, id: "456", source: "flacflow", source_format: "FLAC", track_id: 2, title: "Encore", seconds: 60, coverage: 0.42 },
      { ...item, id: "client-789", source: "subsonic", source_format: null, track_id: 3, title: "Closing", seconds: null, coverage: null },
    ];
    await r.fulfill({ response, json: { ...await response.json(), history } });
  });
  await page.goto("/#/library");
  await page.getByRole("button", { name: "Listening history", exact: true }).click();
  const dialog = page.getByRole("dialog", { name: "Listening history" });
  await dialog.getByRole("button", { name: "Recent plays" }).press("Enter");
  await expect(dialog.getByText("Opening", { exact: true })).toBeVisible();
  const subsonic = dialog.getByRole("listitem").filter({ hasText: "Opening" });
  const measured = dialog.getByRole("listitem").filter({ hasText: "Encore" });
  await expect(subsonic.getByText("Subsonic", { exact: true })).toBeVisible();
  await expect(subsonic).not.toContainText(/Duration unavailable| min|%/);
  await expect(measured.getByText("FlacFlow", { exact: true })).toBeVisible();
  await expect(measured).toContainText("1.0 min · 42% heard");
  await expect(dialog.getByText(/Subsonic clients report/)).toHaveCount(1);
  await expect(subsonic.getByRole("button").first()).toBeDisabled();
  const checkRows = async () => {
    await expect(subsonic.getByText("Source MP3", { exact: true })).toBeVisible();
    await expect(measured.getByText("FLAC", { exact: true })).toBeVisible();
    await expect(dialog.getByRole("listitem").filter({ hasText: "Closing" })).not.toContainText(/Source|FLAC|MP3/);
    await expect(dialog.getByText("Subsonic", { exact: true })).toHaveCount(2);
    expect(await dialog.getByRole("listitem").evaluateAll(rows =>
      rows.every(row => row.scrollWidth <= row.clientWidth + 1))).toBe(true);
  };
  await checkRows();
  await checkMobileThemes(page, async () => {
    await checkRows();
    await page.setViewportSize({ width: 1440, height: 900 });
    await checkRows();
    await page.setViewportSize({ width: 390, height: 844 });
  });
  await page.setViewportSize({ width: 390, height: 844 });
  await page.evaluate(() => { document.documentElement.style.fontSize = "125%"; });
  await checkRows();
  await subsonic.getByRole("button", { name: /Remove/ }).tap();
  await page.keyboard.press("Escape");
  await expect(subsonic).toBeVisible();
});
