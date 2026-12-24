import { checkMobileThemes } from "./mobileThemes";
import fs from "node:fs";
import path from "node:path";
import { expect, test } from "./fixtures";
import type { LibraryScan } from "../src/api/types";

test.use({ locale: "en-US" });

test("keep matching settings until cleared, including the narrow menu", async ({ page }) => {
  await page.goto("/#/settings?tab=system&section=appearance");
  const field = page.getByRole("searchbox");
  const nav = page.getByTestId("settings-nav");
  const options = nav.getByRole("button");
  await nav.waitFor();
  const total = await options.count();
  await field.fill("MusicBrainz");
  await expect(options).toHaveCount(2);
  await page.getByTestId("settings-nav-albums-online").click();
  await expect(page.getByTestId("section-online")).toBeVisible();
  await expect(field).toHaveValue("MusicBrainz");
  await expect(options).toHaveCount(2);
  await page.getByTestId("settings-nav-albums-recognition").press("Enter");
  await expect(page.getByTestId("section-recognition")).toBeVisible();
  await page.setViewportSize({ width: 390, height: 844 });
  const select = page.getByTestId("settings-nav-select");
  await expect(field).toHaveValue("MusicBrainz");
  await expect(select.locator("optgroup option")).toHaveCount(2);
  await select.selectOption("albums#online");
  await expect(field).toHaveValue("MusicBrainz");
  await field.fill("no-such-setting");
  await expect(select).toBeDisabled();
  await field.fill("gapless");
  await select.selectOption("library#playback");
  await expect(page.getByTestId("section-playback")).toBeVisible();
  await expect(field).toHaveValue("gapless");
  await field.fill("");
  await expect(select.locator("option")).toHaveCount(total);
});

test("playback choices persist locally and clearing the saved queue keeps the live queue", async ({ page, api, state }) => {
  const root = path.join(state.exportFlac, "Queue prefs");
  fs.cpSync(path.join(state.source, "Acquisti/2026-12 OTOTOY/Night Signals"), root, { recursive: true });
  const scan = await api.json<LibraryScan>("post", "/api/library/folders", { path: root });
  try {
    await expect.poll(async () => (await api.json<LibraryScan>("get", "/api/library/scan")).status).toBe("done");
    await page.goto("/#/library");
    await page.getByTestId("library-album").click();
    await page.getByTestId("library-detail").getByRole("button", { name: "Add to queue", exact: true }).click();
    await page.goto("/#/settings?tab=library&section=playback");
    const remember = page.getByLabel("Remember the Library queue and position");
    await expect(remember).toBeChecked();
    const replayGain = page.getByRole("combobox", { name: "ReplayGain", exact: true });
    await replayGain.selectOption("album");
    expect(await replayGain.evaluate(element => element.clientWidth)).toBeLessThan(180);
    expect(await replayGain.evaluate(element => element.parentElement!.clientHeight)).toBeLessThan(40);
    await remember.uncheck();
    await expect(page.getByTestId("player-bar")).toBeVisible();
    await page.reload();
    await expect(remember).not.toBeChecked();
    await expect(page.getByRole("combobox", { name: "ReplayGain", exact: true })).toHaveValue("album");
    await expect(page.getByTestId("player-bar")).toHaveCount(0);
    await page.getByTestId("settings-nav-system-appearance").click();
    await expect(page.getByTestId("section-appearance")).toBeVisible();
    await expect(page.locator("[data-menu-bar-toggle]")).toHaveCount(0);
  } finally {
    await api.json("delete", `/api/library/folders/${scan.folder_id}`);
  }
});

test("the desktop bridge keeps the menu bar preference in sync", async ({ page }) => {
  await page.addInitScript(() => {
    Object.defineProperty(window, "webkit", { value: { messageHandlers: { chrome: {
      postMessage(value: { menuBarPlayback?: boolean } | string) {
        if (value === "readMenuBarPlayback") document.documentElement.dataset.menuBarPlayback = "on";
        if (typeof value === "object" && typeof value.menuBarPlayback === "boolean") {
          document.documentElement.dataset.menuBarPlayback = value.menuBarPlayback ? "on" : "off";
        }
      },
    } } } });
  });
  const chrome = fs.readFileSync(path.resolve(import.meta.dirname, "../../packaging/macos/desktop.js"), "utf8");
  await page.addInitScript({ content: `document.addEventListener("DOMContentLoaded", () => {
    const isDemo = false;
    ${chrome}
  });` });
  await page.goto("/#/settings?tab=system&section=appearance");
  const control = page.getByLabel("Show Now Playing in the menu bar");
  await expect(control).toBeChecked();
  await control.uncheck();
  await expect(page.locator("html")).toHaveAttribute("data-menu-bar-playback", "off");
  await page.evaluate(() => { document.documentElement.dataset.menuBarPlayback = "on"; });
  await expect(control).toBeChecked();
});

test("a saved System section follows the move to Library", async ({ page }) => {
  await page.goto("/#/");
  await page.evaluate(() => localStorage.setItem("flacflow.settingsTab", JSON.stringify("system#equalizer")));
  await page.goto("/#/settings");
  await expect(page.getByTestId("settings-content")).toHaveAttribute("data-section", "library#equalizer");
  await expect(page.getByTestId("section-playback")).toHaveCount(0);
  await expect(page.getByTestId("settings-nav-library-equalizer")).toBeInViewport({ ratio: 0.95 });
});

test("listening privacy remembers the local exclusion and asks before shortening retention", async ({ page }) => {
  await page.goto("/#/settings?tab=library&section=privacy");
  const section = page.getByTestId("section-privacy");
  const excluded = section.getByLabel("Exclude this browser from listening history and Last.fm");
  await excluded.check();
  await page.reload();
  await expect(excluded).toBeChecked();
  const retention = section.getByTestId("listening-retention-days");
  const limited = section.getByTestId("listening-retention-limited");
  const wasLimited = await limited.isChecked();
  await limited.check();
  const original = await retention.inputValue();
  await retention.fill("1");
  await section.getByRole("button", { name: "Save", exact: true }).click();
  await page.getByRole("button", { name: "Cancel", exact: true }).click();
  await page.reload();
  await expect(retention).toHaveValue(original);
  await expect(limited).toBeChecked({ checked: wasLimited });
});

test("the sidebar and command menu find the same settings by keyword", async ({ page }) => {
  await page.goto("/#/settings?tab=library&section=home");
  for (const [term, group, id] of [
    ["scrobbling", "library", "lastfm"], ["Discogs", "albums", "online"],
    ["ReplayGain", "library", "playback"], ["gapless", "library", "playback"],
    ["EQ", "library", "equalizer"], ["privacy", "library", "privacy"],
  ] as const) {
    await page.getByRole("searchbox").fill(term);
    const target = page.getByTestId(`settings-nav-${group}-${id}`);
    await expect(target).toBeVisible();
    const label = await target.innerText();
    await page.keyboard.press("Control+k");
    const input = page.getByTestId("command-menu").getByRole("combobox");
    await input.fill(term);
    const results = page.getByTestId("command-menu").getByRole("option");
    if (term === "ReplayGain") {
      await expect(results.filter({ hasText: "Export profiles" })).toBeVisible();
    }
    await results.filter({ hasText: label }).click();
    await expect(page.getByTestId(`section-${id}`)).toBeVisible();
  }
  await page.getByTestId("section-privacy").getByRole("button", { name: "Last.fm", exact: true }).click();
  await expect(page.getByTestId("section-lastfm")).toContainText("External service");
});

test("Library preferences fit narrow and wide layouts in every theme", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.goto("/#/settings?tab=library&section=home");
  for (const id of ["home", "playback", "equalizer", "listeners", "privacy", "lastfm", "subsonic"]) {
    await page.goto(`/#/settings?tab=library&section=${id}`);
    const section = page.getByTestId(`section-${id}`);
    await expect(section).toBeVisible();
    await checkMobileThemes(page, async () => {
      for (const width of [390, 1440]) {
        await page.setViewportSize({ width, height: 900 });
        expect(await section.evaluate(el => el.scrollWidth - el.clientWidth), id).toBeLessThanOrEqual(1);
      }
      await page.setViewportSize({ width: 390, height: 844 });
    });
  }
});
