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
    const copies = page.getByRole("combobox", { name: "Formats" });
    await copies.selectOption("each");
    await expect(card).toHaveCount(2);
    await copies.selectOption("group");
    await card.press("Enter");
    const detail = page.getByTestId("library-detail");
    await expect(detail.getByRole("button", { name: /^MP3 · .*kbps.*48 kHz/ })).toHaveAttribute("aria-pressed", "true");
    await detail.getByRole("button", { name: /^FLAC · 48 kHz \/ 16 bit/ }).click();
    await expect(detail.getByRole("button", { name: /^FLAC · 48 kHz \/ 16 bit/ })).toHaveAttribute("aria-pressed", "true");
    await checkMobileThemes(page, async () => {
      const selector = detail.locator(".record-copies");
      await expect(selector.getByText("Formats", { exact: true })).toBeVisible();
      expect(await selector.evaluate(el => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
      expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(1);
    });
    await expect(detail.getByTestId("library-editions")).toHaveCount(0);
    await detail.getByTestId("record-files").tap();
    const compare = detail.getByRole("button", { name: /Compare copies/ });
    await compare.tap();
    await expect(page.getByRole("button", { name: "Compare track lists" })).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(detail.getByRole("dialog")).toHaveCount(0);
    // WebKit does not focus a tapped button. Verify focus restoration for keyboard activation.
    await compare.press("Enter");
    await expect(detail.getByRole("dialog")).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(compare).toBeFocused();
    await detail.getByTestId("library-back").click();
    await page.getByRole("button", { name: "Tracks", exact: true }).click();
    const row = page.getByTestId("library-track");
    await expect(row).toHaveCount(1);
    await expect(page.getByRole("columnheader", { name: "Audio quality" })).toBeVisible();
    await expect(row).toContainText(/\d+ kbps.*48 kHz/);
    const check = async () => {
      const preferred = row.getByRole("button", { name: "Play Opening in MP3" });
      await expect(preferred).toHaveAttribute("title", /format used when you press Play/);
      await expect(preferred.locator("svg")).toHaveCount(0);
      const colors = await row.locator(".library-copy").evaluateAll(async buttons => {
        await Promise.all(buttons.flatMap(b => b.getAnimations().map(animation => animation.finished)));
        return buttons.map(b => getComputedStyle(b).backgroundColor);
      });
      expect(new Set(colors).size, await page.locator("html").getAttribute("data-theme") ?? "").toBe(2);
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

test("one decision links both formats of each LUX edition", async ({ api, page, state }) => {
  const root = path.join(state.exportFlac, "Editions");
  const source = path.join(state.source, "Acquisti/2026-12 OTOTOY/Night Signals/1_01_Opening.flac");
  for (const [label, count] of [["Standard Edition", 1], ["Complete Works", 2]] as const) {
    for (const format of ["flac", "mp3"]) {
      const dir = path.join(root, format, label);
      fs.mkdirSync(dir, { recursive: true });
      for (let i = 1; i <= count; i++) {
        execFileSync("ffmpeg", ["-v", "error", "-i", source, "-map", "0:a", "-metadata", "album=LUX",
          "-metadata", "edition=" + label, "-metadata", "track=" + i, "-metadata", "title=Song " + i,
          path.join(dir, i + "." + format)]);
      }
    }
  }
  const scan = await api.json<{ folder_id: number }>("post", "/api/library/folders", { path: root });
  try {
    await expect.poll(async () => (await api.json<{ status: string }>("get", "/api/library/scan")).status).toBe("done");
    await page.goto("/#/library");
    const cards = page.getByTestId("library-album");
    await expect(cards).toHaveCount(2);
    await expect(cards.filter({ hasText: "Complete Works" })).toContainText(/FLAC .*48 kHz.*16 bit.*MP3/);
    await cards.filter({ hasText: "Standard Edition" }).press("Enter");
    const editions = page.getByTestId("library-editions");
    await expect(editions).toContainText("Possible editions · 1");
    await editions.getByRole("button", { name: "Review", exact: true }).click();
    const dialog = page.getByRole("dialog");
    await expect(dialog).toContainText("Standard Edition");
    await expect(dialog).toContainText("Complete Works");
    const together = dialog.getByRole("checkbox", { name: /Apply the decision/ });
    await expect(together).toBeChecked();
    await together.uncheck();
    await expect(dialog.getByRole("button", { name: "Compare track lists" })).toHaveCount(3);
    await together.check();
    await expect(dialog.getByRole("button", { name: "Compare track lists" })).toHaveCount(1);
    await checkMobileThemes(page, async () => {
      await expect(dialog.getByRole("button", { name: "Add as another edition" })).toBeVisible();
      expect(await dialog.evaluate(el => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
    });
    await dialog.getByRole("button", { name: "Add as another edition" }).tap();
    const selector = editions.getByRole("combobox");
    await expect(selector).toHaveCount(1);
    const actions = page.locator(".record-actions");
    const geometry = () => actions.evaluate(el => {
      const boxes = (selector: string) => Array.from(el.querySelectorAll(selector), node => node.getBoundingClientRect());
      return {
        heights: boxes("button, select").map(rect => rect.height),
        editionTops: boxes('[data-testid="library-editions"] select, [data-testid="library-editions"] button').map(rect => rect.top),
        overflow: el.scrollWidth - el.clientWidth,
      };
    });
    const desktop = await geometry();
    expect(desktop.heights).toEqual(Array(desktop.heights.length).fill(desktop.heights[0]));
    expect(desktop.editionTops).toEqual(Array(3).fill(desktop.editionTops[0]));
    await expect(selector.locator("option:checked")).toHaveText("Standard Edition · 1 track");
    await expect(selector).not.toContainText("LUX");
    // A long alternate edition affects the intrinsic width of the native select.
    await selector.locator("option:not(:checked)").evaluate(option => {
      option.textContent = "Complete Works · International Anniversary Collector’s Edition · 18 tracks";
    });
    await checkMobileThemes(page, async () => {
      const mobile = await geometry();
      expect(mobile.overflow).toBeLessThanOrEqual(1);
      expect(Math.min(...mobile.heights)).toBeGreaterThanOrEqual(mobile.heights[0]);
    });
    await selector.selectOption({ index: await selector.evaluate((s: HTMLSelectElement) => 1 - s.selectedIndex) });
    await expect(page.getByTestId("library-detail")).toContainText("Song 2");
    await page.getByTestId("library-back").click();
    await page.getByRole("checkbox", { name: "Group editions" }).check();
    await expect(cards).toHaveCount(1);
    await expect(cards).toContainText("2 editions · 4 copies");
  } finally {
    await api.json("delete", `/api/library/folders/${scan.folder_id}`);
  }
});

test("compare alternate versions, adjust suggestions and listen without replacing the queue", async ({ api, page, state }) => {
  const root = path.join(state.exportFlac, "Compare");
  for (const edition of ["Complete Works", "Standard Edition"]) {
    const dir = path.join(root, edition);
    fs.mkdirSync(dir, { recursive: true });
    const tracks = edition === "Complete Works"
      ? ["Opening", "Dios Es Un Stalker (versión Francotiradora)", "Jeanne", "Finale"]
      : ["Opening", "Dios Es Un Stalker", "Finale"];
    tracks.forEach((title, index) => {
      execFileSync("ffmpeg", ["-v", "error", "-f", "lavfi", "-i", "sine=frequency=" + (300 + title.charCodeAt(0) + title.length) + ":duration=6",
        "-metadata", "album=LUX", "-metadata", "artist=ROSALÍA", "-metadata", "albumartist=ROSALÍA",
        "-metadata", "edition=" + edition, "-metadata", "title=" + title, "-metadata", "track=" + (index + 1),
        path.join(dir, index + ".flac")]);
    });
  }
  const scan = await api.json<{folder_id: number}>("post", "/api/library/folders", {path: root});
  try {
    await expect.poll(async () => (await api.json<{status: string}>("get", "/api/library/scan")).status).toBe("done");
    await page.goto("/#/library");
    await page.getByTestId("library-album").filter({hasText:"Complete Works"}).click();
    await page.getByRole("button", {name:"Play album", exact:true}).click();
    await expect(page.getByTestId("player-title")).toContainText("Opening");
    await page.getByTestId("library-editions").getByRole("button", {name:"Review", exact:true}).click();
    await page.getByRole("button", {name:"Compare track lists"}).click();
    const view = page.getByTestId("track-comparison");
    await expect(view).toContainText("2 paired · 1 suggested");
    await expect(view.locator("mark").first()).toContainText("versión Francotiradora");
    const filter = view.getByRole("combobox", { name: "Show", exact: true });
    await filter.selectOption("moved");
    await expect(view).toContainText("Finale");
    await filter.selectOption("extra");
    await expect(view).toContainText("Jeanne");
    await filter.selectOption("alternate");
    await view.getByRole("button", {name:"Listen A/B"}).click();
    const audio = page.getByTestId("audio-comparison");
    await audio.getByRole("button", {name:"Start A/B loop"}).click();
    await audio.getByRole("button", {name:"B · Standard Edition"}).click();
    await expect(audio.getByRole("button", {name:"Pause loop"})).toBeVisible();
    await expect(page.getByTestId("player-toggle")).toHaveAttribute("aria-label", "Play");
    await audio.getByRole("button", {name:"Close", exact:true}).click();
    await expect(page.getByTestId("player-toggle")).toHaveAttribute("aria-label", "Pause");
    await view.getByRole("button", {name:"Pair tracks"}).click();
    await expect(view).toContainText("3 paired · 0 suggested");
    await view.getByRole("button", {name:"Evidence and pairing"}).click();
    await view.getByRole("button", {name:"Unpair"}).click();
    await expect(view).toContainText("2 paired · 0 suggested");
    await view.getByRole("button", {name:"Reset"}).click();
    await expect(view).toContainText("2 paired · 1 suggested");
    await filter.selectOption("all");
    await checkMobileThemes(page, async () => {
      expect(await view.evaluate(el => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
    });
    await page.keyboard.press("Escape");
    await expect(view).toHaveCount(0);
  } finally {
    await api.json("delete", `/api/library/folders/${scan.folder_id}`);
  }
});
