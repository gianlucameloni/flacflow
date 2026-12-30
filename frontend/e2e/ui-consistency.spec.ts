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

test("table headers share one style and stay on one line", async ({ api, page, state }) => {
  await withLibrary(api, state, async () => {
    await api.openWorkspace("Acquisti");
    const [album] = await api.albums();
    for (const [url, open] of [
      ["/#/", null], [`/#/album/${album!.id}?review=normalize`, "[data-testid^=norm-]"], ["/#/settings?tab=automation&section=auto", null], ["/#/library", "Tracce"],
    ] as const) {
      await page.goto(url);
      if (open === "Tracce") await page.locator(".library-rail").getByRole("button", { name: open, exact: true }).click();
      const heads = page.locator("thead:not(.sr-only) th:visible");
      if (url.includes("normalize")) await expect(page.locator(".norm-dialog")).toBeVisible();
      else await expect(heads.first()).toBeVisible();
      for (const width of [1440, 1024]) {
        await page.setViewportSize({ width, height: 900 });
        await eachSkin(page, async (name) => {
          const looks = await heads.evaluateAll((items) => items.filter((el) => el.textContent?.trim()).map((el) => {
            const s = getComputedStyle(el), range = document.createRange();
            range.selectNodeContents(el);
            const tops = new Set([...range.getClientRects()].filter((r) => r.width > 1).map((r) => Math.round((r.top + r.bottom) / 16)));
            return { look: [s.fontWeight, s.fontSize, s.textTransform, s.color].join(), lines: tops.size, text: el.textContent };
          }));
          expect([...new Set(looks.map((x) => x.look))].length, `${name} ${url}`).toBeLessThanOrEqual(1);
          expect(looks.filter((x) => x.lines > 1), `${name} ${url} ${width}`).toEqual([]);
        });
      }
    }
  });
});

test("empty checkboxes keep a visible border", async ({ api, page }) => {
  await api.openWorkspace("Acquisti");
  await page.goto("/#/");
  const box = page.locator("tr[data-album-id] input[type=checkbox]").first();
  await expect(box).toBeVisible();
  await eachSkin(page, async (name) => {
    const ratio = await box.evaluate((el) => {
      const cv = document.createElement("canvas").getContext("2d", { willReadFrequently: true })!;
      const lum = (color: string) => {
        cv.fillStyle = "#000"; cv.fillRect(0, 0, 1, 1); cv.fillStyle = color; cv.fillRect(0, 0, 1, 1);
        const [r, g, b] = [...cv.getImageData(0, 0, 1, 1).data].map((v) => (v / 255 <= 0.03928 ? v / 255 / 12.92 : ((v / 255 + 0.055) / 1.055) ** 2.4));
        return 0.2126 * r! + 0.7152 * g! + 0.0722 * b!;
      };
      const a = lum(getComputedStyle(el).borderTopColor), b = lum(getComputedStyle(el).backgroundColor);
      return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
    });
    expect(ratio, name).toBeGreaterThanOrEqual(3);
  });
});

test("coverage bars have the same length", async ({ api, page }) => {
  await api.openWorkspace("Acquisti");
  await page.goto("/#/?coverage=1");
  const rows = page.getByTestId("coverage-dialog").getByTestId("coverage-row");
  await expect(rows.first()).toBeVisible();
  const widths = await rows.getByRole("img").evaluateAll((bars) => bars.map((el) => Math.round(el.getBoundingClientRect().width)));
  expect(widths.length).toBeGreaterThan(2);
  expect([...new Set(widths)]).toHaveLength(1);
});

test("pages fit a phone with text at 200%", async ({ api, page }) => {
  await api.openWorkspace("Acquisti");
  await page.setViewportSize({ width: 390, height: 844 });
  for (const [url, ready] of [
    ["/#/", "tr[data-album-id]"], ["/#/settings?tab=export&section=profiles", "[data-testid=naming-presets-flac]"],
    ["/#/settings?tab=library&section=equalizer", "[data-testid=section-equalizer]"], ["/#/library", "main h1"],
  ] as const) {
    await page.goto(url);
    await expect(page.locator(ready).first()).toBeVisible();
    await page.evaluate(() => { document.documentElement.style.fontSize = "200%"; });
    await eachSkin(page, async (name) => {
      expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth), `${name} ${url}`).toBeLessThanOrEqual(0);
    });
    await page.evaluate(() => { document.documentElement.style.fontSize = ""; });
  }
});

test("the Normalize steps keep their background to the bottom", async ({ api, page }) => {
  await api.openWorkspace("Acquisti/HDtracks");
  const [album] = await api.albums();
  await page.goto(`/#/album/${album!.id}?review=normalize`);
  const side = page.locator(".norm-nav");
  await expect(side).toBeVisible();
  const gap = await side.evaluate((el) => {
    const body = el.closest("[data-dialog-body]")!;
    body.scrollTop = body.scrollHeight;
    return body.getBoundingClientRect().bottom - el.getBoundingClientRect().bottom;
  });
  expect(gap).toBeLessThanOrEqual(1);
});

test("sections that open share one chevron", async ({ page }) => {
  await page.goto("/#/settings?tab=export&section=profiles");
  await expect(page.getByTestId("naming-presets-flac")).toBeVisible();
  const marks = await page.locator("main summary:not(.btn)").evaluateAll((items) => items.map((el) => {
    const mark = getComputedStyle(el, "::before");
    return `${mark.maskImage || mark.webkitMaskImage} ${getComputedStyle(el).listStyleType}`;
  }));
  expect(marks.length).toBeGreaterThan(1);
  expect([...new Set(marks)]).toHaveLength(1);
  expect(marks[0]).toMatch(/^url.* none$/);
});

test("the Library shows its empty page actions only after the folders load", async ({ page }) => {
  let release = () => {};
  const held = new Promise<void>((resolve) => { release = resolve; });
  await page.route("**/api/library/folders", async (route) => { await held; await route.fallback(); });
  await page.goto("/#/library");
  const main = page.getByRole("main"), history = main.getByRole("button", { name: "Cronologia di ascolto" });
  await expect(main.getByText("Caricamento…").first()).toBeVisible();
  await expect(history).toHaveCount(0);
  release();
  await expect(history).toBeVisible();
});

test("album cards underline only their title on hover and keyboard focus", async ({ api, page, state }) => {
  await withLibrary(api, state, async () => {
    await page.goto("/#/library");
    const album = page.getByTestId("library-album").first();
    await eachSkin(page, async name => {
      await album.hover();
      await expect(album, name).toHaveCSS("text-decoration-line", "none");
      await expect(album.locator("strong"), name).toHaveCSS("text-decoration-line", "underline");
      await page.mouse.move(1, 1);
      await page.keyboard.press("Tab");
      await album.focus();
      await expect(album, name).toHaveCSS("outline-style", "solid");
      await expect(album, name).toHaveCSS("text-decoration-line", "none");
      await expect(album.locator("strong"), name).toHaveCSS("text-decoration-line", "underline");
      await page.keyboard.press("Shift+Tab");
    });
  });
});

test("radios without a choice stay empty and a mixed checkbox keeps its mark", async ({ page }) => {
  await page.goto("/#/settings");
  await page.getByTestId("settings-content").waitFor();
  await page.evaluate(() => {
    const group = document.createElement("div");
    group.id = "test-options";
    group.style.cssText = "position:fixed;top:50%;z-index:9999";
    group.innerHTML = '<input type="radio" name="test"><input type="radio" name="test"><input type="checkbox">';
    group.querySelectorAll("input")[2]!.indeterminate = true;
    document.body.prepend(group);
  });
  const controls = page.locator("#test-options input");
  await eachSkin(page, async name => {
    await controls.evaluateAll(inputs => { (inputs[0] as HTMLInputElement).checked = false; });
    const style = () => controls.evaluateAll(inputs => inputs.map(i => ({
      fill: getComputedStyle(i).backgroundColor, mark: getComputedStyle(i, "::before").content,
    })));
    const empty = await style();
    expect(empty[0], name).toEqual(empty[1]);
    expect(empty[0]!.mark, name).toBe("none");
    expect(empty[2]!.mark, name).not.toBe("none");
    await controls.first().check();
    const picked = await style();
    expect(picked[0]!.fill, name).not.toBe(empty[0]!.fill);
    expect(picked[1], name).toEqual(empty[1]);
  });
});

test("album genres are independent, opt-in and readable across themes", async ({ api, page }) => {
  await page.addInitScript(() => localStorage.setItem("flacflow.lang", "en"));
  await api.openWorkspace("Acquisti/2026-12 OTOTOY");
  const [album] = await api.albums();
  const requests: string[] = [];
  page.on("request", r => { if (r.url().endsWith("/metadata-review/genres")) requests.push(r.postData() ?? ""); });
  await page.goto("/#/album/" + album!.id);
  await page.getByTestId("normalize-album").click();
  const next = page.getByTestId("norm-next");
  await next.click();
  await next.click();
  await next.click();
  const panel = page.getByTestId("genre-review");
  await expect(panel).toBeVisible();
  expect(requests).toHaveLength(0);
  const reference = await page.getByTestId("review-sources").innerText();
  await page.getByTestId("genre-search").click();
  const option = panel.getByRole("checkbox", { name: /Pop Punk/i });
  await expect(option).not.toBeChecked();
  expect(JSON.parse(requests[0]!).providers).toEqual(["musicbrainz", "discogs"]);
  await option.focus();
  await page.keyboard.press("Space");
  await expect(option).toBeChecked();
  await expect(page.getByTestId("review-sources")).toHaveText(reference);
  await page.getByTestId("norm-section-undo").click();
  await expect(option).not.toBeChecked();
  await option.check();
  await page.setViewportSize({ width: 390, height: 844 });
  await eachSkin(page, async name => {
    expect(await panel.evaluate(el => el.scrollWidth <= el.clientWidth + 1), name).toBeTruthy();
    await expect(panel.getByRole("radio", { name: /Add to each/ })).toBeChecked();
  });
  await page.getByTestId("norm-save").click();
  await expect(page.getByTestId("normalization")).toContainText("Draft saved");
  await page.reload();
  await expect(option).toBeChecked();
  expect(requests).toHaveLength(1);
  await next.click();
  await expect(page.getByTestId("review-sources")).toContainText("Pop Punk");
  await expect(page.getByTestId("review-sources")).toContainText("MusicBrainz release group");
});
