import type { Locator, Page } from "@playwright/test";
import { type Api, expect, test } from "./fixtures";

async function openTracks(page: Page, api: Api, view: "album" | "all") {
  await api.openWorkspace("Acquisti/2026-12 OTOTOY");
  if (view === "album") {
    const [album] = await api.albums();
    await page.goto(`/#/album/${album!.id}`);
  } else {
    await page.goto("/#/");
    await page.getByRole("tab", { name: "Tutte le tracce" }).click();
  }
  const grid = page.getByTestId("track-grid");
  await expect(grid).toBeVisible();
  return grid;
}

async function expectReachable(editor: Locator) {
  await expect(editor).toBeFocused();
  await expect.poll(() => editor.evaluate((input) => {
    const { left, top, width, height } = input.getBoundingClientRect();
    return document.elementFromPoint(left + width / 2, top + height / 2) === input;
  })).toBe(true);
}

for (const view of ["album", "all"] as const) {
  test(`the first double click edits the intended row in ${view} at 1024px`, async ({ page, api }) => {
    await page.setViewportSize({ width: 1024, height: 768 });
    const grid = await openTracks(page, api, view);
    const title = grid.locator('[data-cell$=":tag:TITLE"]').first();
    const value = await title.innerText();
    await title.dblclick();
    const editor = title.getByTestId("cell-editor");
    await expectReachable(editor);
    await expect(editor).toHaveValue(value);
  });
}

for (const width of [1024, 1279, 1280]) {
  test(`inline editing stays reachable at ${width}px`, async ({ page, api }) => {
    await page.setViewportSize({ width, height: 768 });
    const grid = await openTracks(page, api, width === 1024 ? "album" : "all");
    const title = grid.locator('[data-cell$=":tag:TITLE"]').first();
    const editor = page.getByTestId("cell-editor");
    const drawer = page.getByTestId("side-drawer");
    if (width === 1280) await expect(page.getByTestId("side-aside")).toBeVisible();

    await title.click();
    await expect(drawer).toHaveCount(0);
    await page.keyboard.press("Enter");
    await expectReachable(editor);
    await editor.fill("New title");
    await editor.press("Enter");
    await expect(title).toHaveText("New title");

    await title.dblclick();
    await expectReachable(editor);
    await editor.fill("Second title");
    await editor.press("Tab");
    await expect(title).toHaveText("Second title");
    await expect(grid.locator('[data-active="1"]')).not.toHaveAttribute("data-cell", /:tag:TITLE$/);

    await title.click();
    if (width < 1280) {
      await grid.locator("[data-row-id] input[type=checkbox]").nth(1).check();
      await expect(drawer).toBeVisible();
      await grid.focus();
    }
    await page.keyboard.press("X");
    await expectReachable(editor);
    await expect(editor).toHaveValue("X");
    await expect(drawer).toHaveCount(0);
    await editor.press("Escape");
    await expect(title).toHaveText("Second title");
  });
}

test("grid keyboard navigation reaches its controls and the toolbar in both directions", async ({ page, api, browserName }) => {
  // On macOS WebKit, Option+Tab includes buttons even when full keyboard access is off.
  const tab = browserName === "webkit" && process.platform === "darwin" ? "Alt+Tab" : "Tab";
  await page.setViewportSize({ width: 1440, height: 900 });
  const grid = await openTracks(page, api, "album");
  const cover = grid.locator('[data-cell$=":_cover"]').first();
  await cover.click();
  await page.keyboard.press(`Shift+${tab}`);
  await expect(page.getByTestId("panel-toggle")).toBeFocused();

  await cover.click();
  const columns = await grid.locator("[data-col-head]").count();
  for (let col = 1; col < columns; col++) await page.keyboard.press(tab);
  await expect(grid).toBeFocused();
  await page.keyboard.press(tab);
  await expect(grid.getByRole("checkbox").first()).toBeFocused();
  await page.keyboard.press(tab);
  const sort = grid.locator('[data-col-head="_cover"] button').first();
  await expect(sort).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(sort.locator("xpath=ancestor-or-self::*[@role='columnheader'][1]")).toHaveAttribute("aria-sort", "ascending");
  await page.keyboard.press(tab);
  await expect(grid.getByTestId("colmenu-_cover")).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("menu")).toBeVisible();
  await page.keyboard.press("Escape");

  await grid.focus();
  await page.keyboard.press("Escape");
  await expect(grid.locator('[data-active="1"]')).toHaveCount(0);
  await expect(page.getByTestId("selection-count")).toHaveCount(0);
  await page.keyboard.press(`Shift+${tab}`);
  await expect(page.getByTestId("panel-toggle")).toBeFocused();
});

test("slash focuses the filter with an active cell and stays literal during editing", async ({ page, api }) => {
  const grid = await openTracks(page, api, "all");
  const title = grid.locator('[data-cell$=":tag:TITLE"]').first();
  const originalTitle = await title.innerText();
  await title.click();
  await page.keyboard.press("/");
  const filter = page.locator("[data-filter-input]");
  await expect(filter).toBeFocused();
  await expect(page.getByTestId("selection-count")).toBeVisible();
  await filter.fill(originalTitle);
  await filter.press("Enter");
  await expect(grid.locator("[data-row-id]")).toHaveCount(1);
  await expect(title).toHaveText(originalTitle);

  await title.dblclick();
  const editor = page.getByTestId("cell-editor");
  await expect(editor).toBeFocused();
  await page.keyboard.press("/");
  await expect(editor).toHaveValue(`${originalTitle}/`);
  await editor.press("Escape");
  await expect(title).toHaveText(originalTitle);
});

test("grouped tracks place TITLE before the path and preserve an existing layout", async ({ page, api }) => {
  await page.setViewportSize({ width: 1024, height: 768 });
  const grid = await openTracks(page, api, "all");
  const cols = () => grid.locator("[data-col-head]").evaluateAll((headers) => headers.map((header) => header.getAttribute("data-col-head")));
  const order = await cols();
  expect(order.indexOf("_path")).toBe(order.indexOf("tag:TITLE") + 1);
  const titleHead = grid.locator('[data-col-head="tag:TITLE"]');
  expect((await titleHead.boundingBox())!.x).toBeLessThan(1024);

  await page.evaluate(() => localStorage.setItem("flacflow.grid.layout.all", JSON.stringify({
    order: [], hidden: [], custom: [], widths: { _path: 255 },
  })));
  await page.reload();
  await page.getByRole("tab", { name: "Tutte le tracce" }).click();
  await expect(titleHead).toBeAttached();
  const legacyOrder = await cols();
  expect(legacyOrder.indexOf("_path")).toBeLessThan(legacyOrder.indexOf("tag:TITLE"));
  await expect(grid.locator('[data-col-head="_path"]')).toHaveCSS("width", "255px");
});
