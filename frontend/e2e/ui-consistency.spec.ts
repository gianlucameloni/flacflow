import fs from "node:fs";
import path from "node:path";
import type { LibraryScan } from "../src/api/types";
import { type Api, expect, test } from "./fixtures";
import type { E2EState } from "./env";
import type { Page } from "@playwright/test";

// Look shared by neighbouring controls, in every theme. Themes style the same elements separately,
// so a rule that holds in Default can break in the other three.
const SKINS = [["default", "light"], ["default", "dark"], ["archivio", "light"], ["console", "dark"], ["vetro", "dark"]] as const;

async function eachSkin(page: Page, check: (name: string) => Promise<void>) {
  await page.emulateMedia({ reducedMotion: "reduce" });
  for (const [theme, colorScheme] of SKINS) {
    await page.emulateMedia({ colorScheme, reducedMotion: "reduce" });
    await page.evaluate((id) => {
      localStorage.setItem("flacflow.theme", id);
      window.dispatchEvent(new StorageEvent("storage", { key: "flacflow.theme", newValue: id }));
    }, theme);
    await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
    await check(`${theme} ${colorScheme}`);
  }
}

async function withLibrary(api: Api, state: E2EState, run: () => Promise<void>) {
  const root = path.join(state.exportFlac, "Consistency");
  fs.cpSync(path.join(state.source, "Acquisti/HDtracks"), root, { recursive: true });
  const scan = await api.json<LibraryScan>("post", "/api/library/folders", { path: root });
  try {
    await expect.poll(async () => (await api.json<LibraryScan>("get", "/api/library/scan")).status).toBe("done");
    await run();
  } finally {
    await api.json("delete", `/api/library/folders/${scan.folder_id}`);
  }
}

test("Library menu entries share one look and keep the selection while hovered", async ({ api, page, state }) => {
  await withLibrary(api, state, async () => {
    await page.goto("/#/library");
    const rail = page.locator(".library-rail");
    await rail.getByRole("button", { name: "Album", exact: true }).click();
    await eachSkin(page, async (name) => {
      await page.mouse.move(700, 5);
      const looks = await rail.locator(".library-group > button:not([aria-pressed=true])").evaluateAll((items) =>
        items.map((el) => { const s = getComputedStyle(el); return [s.backgroundColor, s.backgroundImage, s.borderTopColor, s.boxShadow, s.color, s.fontSize].join(); }));
      expect(looks.length, name).toBeGreaterThan(8);
      expect([...new Set(looks)], name).toHaveLength(1);
      const selected = rail.locator("button[aria-pressed=true]");
      const fill = await selected.evaluate((el) => getComputedStyle(el).backgroundColor);
      await selected.hover();
      expect(await selected.evaluate((el) => getComputedStyle(el).backgroundColor), name).toBe(fill);
    });
    // The menu becomes one scrolling row on narrow screens.
    await page.setViewportSize({ width: 390, height: 844 });
    const heights = await rail.locator(".nav-item").evaluateAll((items) => items.map((el) => Math.round(el.getBoundingClientRect().height)));
    expect([...new Set(heights)]).toHaveLength(1);
    await page.setViewportSize({ width: 1280, height: 720 });
    // A dialog opened from the menu keeps the title size of every other dialog.
    await rail.getByRole("button", { name: "Statistiche della libreria" }).click();
    const title = page.getByRole("dialog").getByRole("heading", { level: 2 });
    await expect(title).toHaveCSS("text-transform", "none");
    await expect(title).toHaveCSS("opacity", "1");
  });
});

test("selected Library tracks are highlighted", async ({ api, page, state }) => {
  await withLibrary(api, state, async () => {
    await page.goto("/#/library");
    await page.locator(".library-rail").getByRole("button", { name: "Tracce", exact: true }).click();
    const rows = page.getByTestId("library-track");
    await rows.first().getByRole("checkbox").check();
    await eachSkin(page, async (name) => {
      const fill = (i: number) => rows.nth(i).evaluate((el) => getComputedStyle(el).backgroundColor);
      expect(await fill(0), name).not.toBe(await fill(1));
    });
  });
});

test("Settings stays marked in the main menu inside a section", async ({ page }) => {
  await page.goto("/#/settings?tab=albums&section=tags");
  await expect(page.getByRole("link", { name: "Impostazioni", exact: true })).toHaveAttribute("aria-current", "page");
});

test("selects match the height and corners of text fields", async ({ page }) => {
  await page.goto("/#/settings?tab=export&section=encoders");
  await expect(page.locator(".ff-settings-content select").first()).toBeVisible();
  await eachSkin(page, async (name) => {
    const boxes = await page.locator(".ff-settings-content :is(select, input:not([type=checkbox])):is(.input, .select):visible").evaluateAll((items) =>
      items.map((el) => `${Math.round(el.getBoundingClientRect().height)} ${getComputedStyle(el).borderRadius}`));
    expect(boxes.length, name).toBeGreaterThan(3);
    expect([...new Set(boxes)], name).toHaveLength(1);
  });
});

test("sliders use the accent of the theme", async ({ api, page }) => {
  await api.openWorkspace("Acquisti/HDtracks");
  await page.goto("/#/");
  await page.getByTestId("workspace-play").first().click();
  await page.getByTestId("player-eq-open").click();
  const sliders = page.getByTestId("player-eq").locator("input[type=range]:not(.ff-seek)");
  await expect(sliders.first()).toBeVisible();
  await eachSkin(page, async (name) => {
    for (const color of await sliders.evaluateAll((items) => items.map((el) => getComputedStyle(el).accentColor))) expect(color, name).not.toBe("auto");
  });
});

test("focus outlines fit inside the settings list", async ({ page }) => {
  await page.goto("/#/settings?tab=albums&section=tags");
  const entry = page.getByTestId("settings-nav-albums-rules");
  await entry.focus();
  const gap = await entry.evaluate((el) => {
    const item = el.getBoundingClientRect(), list = el.closest("[data-settings-list]")!;
    const box = list.getBoundingClientRect();
    return Math.min(item.left - box.left, box.left + list.clientWidth - item.right);
  });
  expect(gap).toBeGreaterThanOrEqual(4);
});

test.describe("mobile", () => {
  test.use({ viewport: { width: 390, height: 844 } });

  test("the selection bar spans the screen and labels wrap between words", async ({ api, page }) => {
    await api.openWorkspace("Acquisti/HDtracks");
    await page.goto("/#/");
    await page.locator("tr[data-album-id]").first().getByRole("checkbox").check();
    await eachSkin(page, async (name) => {
      const zone = (await page.locator('[data-zone="selection"]').boundingBox())!;
      expect(zone.width, name).toBeGreaterThan(330);
    });
    await page.goto("/#/settings?tab=albums&section=tags");
    const add = page.getByRole("button", { name: "Aggiungi", exact: true }).first();
    await expect(add).toBeVisible();
    await eachSkin(page, async (name) => {
      const lines = await add.evaluate((el) => {
        const range = document.createRange();
        range.selectNodeContents(el);
        return new Set([...range.getClientRects()].filter((r) => r.width > 1).map((r) => Math.round(r.bottom / 8))).size;
      });
      expect(lines, name).toBe(1);
    });
  });

  test("long paths wrap inside alerts and folder lists", async ({ api, page }) => {
    const long = `/volumes/${"music-archive-with-a-long-name".repeat(4)}/flac`;
    await api.openWorkspace("Acquisti/HDtracks");
    await page.route("**/api/export/plan", (route) => route.fulfill({ status: 409, json: { detail: `Cannot write to ${long}` } }));
    await page.goto("/#/export");
    const alert = page.getByTestId("plan-failed");
    await expect(alert).toContainText(long);
    expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(0);
    await page.route("**/api/export/folders*", (route) => route.fulfill({ json: { path: "", parent: null, is_root: false, blocked: null, entries: [{ name: long, path: long, is_root: true, blocked: null }] } }));
    await page.goto("/#/tools/apply-structure");
    await page.getByTestId("restructure-flac-choose").click();
    const entry = page.getByTestId("folder-picker").getByRole("listitem").first();
    await expect(entry).toContainText(long);
    expect(await entry.evaluate((el) => el.parentElement!.scrollWidth - el.parentElement!.clientWidth)).toBeLessThanOrEqual(0);
  });
});

test("a failed request shows the error and can be retried", async ({ api, page }) => {
  await api.openWorkspace("Acquisti/HDtracks");
  for (const [url, request, ready] of [
    ["/#/export", "**/api/export/runs", "selection-summary"],
    ["/#/settings?tab=export&section=profiles", "**/api/export-profiles", "naming-presets-flac"],
    ["/#/settings?tab=albums&section=tags", "**/api/settings/general", "schema-chip"],
  ] as const) {
    await page.goto("about:blank");
    let failing = true;
    await page.route(request, (route) => failing ? route.fulfill({ status: 500, json: { detail: "Database is locked" } }) : route.fallback());
    await page.goto(url);
    const main = page.getByRole("main");
    await expect(main.getByRole("alert").first()).toContainText("Database is locked");
    await expect(main.getByText("Caricamento…")).toHaveCount(0);
    failing = false;
    await main.getByRole("button", { name: "Riprova" }).click();
    await expect(page.getByTestId(ready).first()).toBeVisible();
    await expect(main.getByText("Database is locked")).toHaveCount(0);
  }
});

test("neighbouring controls share their height and corners", async ({ api, page, state }) => {
  await withLibrary(api, state, async () => {
    for (const [url, area] of [
      ["/#/library", ".library-filter-row"], ["/#/library", ".library-search"], ["/#/settings?tab=albums&section=rules", ".ff-settings-content"],
      ["/#/settings?tab=library&section=equalizer", ".ff-settings-content"],
    ] as const) {
      await page.goto("/#/library");
      if (url === "/#/library") await page.locator(".library-rail").getByRole("button", { name: "Album", exact: true }).click();
      else await page.goto(url);
      const controls = page.locator(area).locator(".btn:visible, .input:visible, .select:visible");
      await expect(controls.first()).toBeVisible();
      await eachSkin(page, async (name) => {
        const mixed = await controls.evaluateAll((items) => items.flatMap((el, i) => {
          const next = items[i + 1];
          if (!next || next.parentElement !== el.parentElement) return [];
          const a = el.getBoundingClientRect(), b = next.getBoundingClientRect();
          if (Math.abs(a.height - b.height) <= 1) return [];
          return b.left >= a.right && b.top < a.bottom ? [`${el.textContent || el.tagName} ${a.height} / ${next.textContent || next.tagName} ${b.height}`] : [];
        }));
        expect(mixed, `${name} ${url} ${area}`).toEqual([]);
      });
    }
  });
});

test("the suggested step of a Workspace row stands out", async ({ api, page }) => {
  await api.openWorkspace("Acquisti/HDtracks");
  await page.goto("/#/");
  const step = page.getByTestId("workspace-guide-row").first();
  await expect(step).toBeVisible();
  await eachSkin(page, async (name) => {
    const [fill, plain] = await Promise.all([step, page.getByTestId("workspace-export").or(page.locator(".btn:not(.btn-accent,.btn-primary,.btn-ghost)")).first()]
      .map((el) => el.evaluate((node) => getComputedStyle(node).backgroundColor)));
    expect(fill, name).not.toBe(plain);
  });
});
