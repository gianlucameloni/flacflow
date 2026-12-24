import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { expect, test } from "./fixtures";
import { checkMobileThemes } from "./mobileThemes";

test.use({ locale: "en-US", hasTouch: true, viewport: { width: 1440, height: 900 } });

test("one row per track, device preference and explicit copies", async ({ api, page, state }) => {
  const root = path.join(state.exportFlac, "Music");
  const source = path.join(state.source, "Acquisti/2026-12 OTOTOY/Night Signals/1_01_Opening.flac");
  const flac = path.join(root, "FLAC/Night Signals");
  const mp3 = path.join(root, "MP3/Night Signals");
  for (const dir of [flac, mp3]) fs.mkdirSync(dir, { recursive: true });
  // The purchase fixture has no track numbers. Set them on both disposable exports.
  for (const [dir, name] of [[flac, "01.flac"], [mp3, "01.mp3"]] as const) {
    execFileSync("ffmpeg", ["-v", "error", "-i", source, "-map", "0:a", "-metadata", "track=1", path.join(dir, name)]);
  }
  const scan = await api.json<{ folder_id: number }>("post", "/api/library/folders", { path: root });
  try {
    await expect.poll(async () => (await api.json<{ status: string }>("get", "/api/library/scan")).status).toBe("done");
    await page.goto("/#/settings?tab=library&section=playback");
    const format = page.getByRole("combobox", { name: "Preferred Library format" });
    await expect(format).toHaveValue("");
    await format.selectOption("MP3");
    await page.reload();
    await expect(format).toHaveValue("MP3");
    await page.goto("/#/library");
    const card = page.getByTestId("library-album");
    await expect(card).toHaveCount(1);
    await expect(card).toContainText("MP3 / FLAC");
    const copies = page.getByRole("combobox", { name: "Export copies" });
    await copies.selectOption("each");
    await expect(card).toHaveCount(2);
    await copies.selectOption("group");
    await card.press("Enter");
    const detail = page.getByTestId("library-detail");
    await expect(detail.getByRole("button", { name: "MP3", exact: true })).toHaveAttribute("aria-pressed", "true");
    await detail.getByRole("button", { name: "FLAC", exact: true }).click();
    await expect(detail.getByRole("button", { name: "FLAC", exact: true })).toHaveAttribute("aria-pressed", "true");
    await detail.getByTestId("library-back").click();
    await page.getByRole("button", { name: "Tracks", exact: true }).click();
    const row = page.getByTestId("library-track");
    await expect(row).toHaveCount(1);
    const check = async () => {
      await expect(row.getByRole("button", { name: "Play Opening in MP3" })).toBeVisible();
      await expect(row.getByRole("button", { name: "Play Opening in FLAC" })).toBeVisible();
      expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(1);
    };
    await checkMobileThemes(page, async () => {
      await check();
      await page.setViewportSize({ width: 1440, height: 900 });
      await check();
      await page.setViewportSize({ width: 390, height: 844 });
    });
    await page.setViewportSize({ width: 390, height: 844 });
    await page.evaluate(() => { document.documentElement.style.fontSize = "125%"; });
    const copy = page.waitForResponse(r => r.url().endsWith("/api/library/queue"));
    await row.getByRole("button", { name: "Play Opening in FLAC" }).tap();
    const { items } = await (await copy).json();
    expect(items).toHaveLength(1);
    expect(items[0].format).toMatch(/^FLAC/);
    await copies.selectOption("each");
    await expect(row).toHaveCount(2);
  } finally {
    await api.json("delete", `/api/library/folders/${scan.folder_id}`);
  }
});
