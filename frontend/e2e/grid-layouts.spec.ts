import type { Page } from "@playwright/test";
import { expect, test } from "./fixtures";

async function openLayouts(page: Page, title: string) {
  await page.getByTestId("columns-button").click();
  await page.getByRole("menuitem", { name: title }).click();
  const dialog = page.getByTestId("grid-layouts");
  await expect(dialog).toBeVisible();
  return dialog;
}

test("Italian layouts retain legacy settings and save column changes per layout", async ({ page, api }) => {
  await api.openWorkspace("Acquisti/HDtracks/Aria Nova - Spectrum");
  await page.addInitScript(() => {
    const key = "flacflow.grid.layout.album";
    if (!localStorage.getItem(key)) {
      localStorage.setItem(key, JSON.stringify({
        order: ["tag:TITLE", "tag:PERSONAL"],
        hidden: ["tag:ARTIST"],
        custom: ["PERSONAL"],
        widths: { "tag:TITLE": 283 },
      }));
    }
  });
  const [album] = await api.albums();
  await page.goto(`/#/album/${album!.id}`);
  const grid = page.getByTestId("track-grid");
  const title = grid.locator('[data-col-head="tag:TITLE"]');
  const custom = grid.locator('[data-col-head="tag:PERSONAL"]');
  const artist = grid.locator('[data-col-head="tag:ARTIST"]');

  await expect(custom).toBeVisible();
  await expect(artist).toHaveCount(0);
  expect((await title.boundingBox())!.width).toBeCloseTo(283, 0);

  const dialog = await openLayouts(page, "Layout delle colonne");
  await dialog.getByLabel("Nome del layout").fill("Sala");
  await dialog.getByRole("button", { name: "Salva come nuovo layout" }).click();
  await dialog.getByLabel("Nome del layout").fill(" sala ");
  await expect(dialog.getByRole("status")).toHaveText("Esiste già un layout con questo nome.");
  await dialog.getByRole("button", { name: "Chiudi", exact: true }).click();

  await page.getByTestId("columns-button").click();
  await page.getByRole("menuitem", { name: "Valori predefiniti" }).click();
  await page.keyboard.press("Escape");
  await expect(custom).toHaveCount(0);
  await expect(artist).toBeVisible();
  await page.reload();
  await expect(artist).toBeVisible();

  await openLayouts(page, "Layout delle colonne");
  await dialog.getByRole("button", { name: "Applica il layout «Layout di lavoro»" }).click();
  await dialog.getByRole("button", { name: "Chiudi", exact: true }).click();
  await expect(custom).toBeVisible();
  expect((await title.boundingBox())!.width).toBeCloseTo(283, 0);
});

test("English layouts are mode-specific and confirmed removal restores the working layout", async ({ page, api }) => {
  await page.addInitScript(() => localStorage.setItem("flacflow.lang", "en"));
  await api.openWorkspace("Acquisti/HDtracks/Aria Nova - Spectrum");
  const [album] = await api.albums();
  await page.goto(`/#/album/${album!.id}`);
  const dialog = await openLayouts(page, "Column layouts");
  await dialog.getByLabel("Layout name").fill("Library");
  await dialog.getByRole("button", { name: "Save as new layout" }).click();

  await page.goto("/#/");
  await page.getByRole("tab", { name: "All tracks" }).click();
  await openLayouts(page, "Column layouts");
  await expect(dialog.getByText("Library")).toHaveCount(0);

  await page.goto(`/#/album/${album!.id}`);
  await openLayouts(page, "Column layouts");
  await dialog.getByRole("button", { name: "Remove layout “Library”" }).click();
  const confirmation = page.getByRole("dialog", { name: "Remove layout “Library”" });
  await expect(confirmation).toBeVisible();
  await confirmation.getByRole("button", { name: "Cancel" }).click();
  await expect(dialog.getByText("Library")).toBeVisible();

  await dialog.getByRole("button", { name: "Remove layout “Library”" }).click();
  await confirmation.getByRole("button", { name: "Remove", exact: true }).click();
  await expect(dialog.getByText("Library")).toHaveCount(0);
  await expect(dialog.getByRole("listitem").filter({ hasText: "Working layout" })).toContainText("In use");
});

test("All tracks distinguishes the workspace album from the editable ALBUM tag", async ({ api, page }) => {
  await api.openWorkspace("Acquisti/HDtracks/Aria Nova - Spectrum");
  const [album] = await api.albums();
  const { tracks } = await api.json<{ tracks: { id: number }[] }>("get", "/api/albums/" + album!.id + "/tracks");
  await api.json("post", "/api/tracks/edit", { items: [
    { track_id: tracks[0]!.id, ops: [{ op: "set", key: "ALBUM", values: ["Single-track title"] }] },
  ] });
  await page.addInitScript(() => {
    localStorage.setItem("flacflow.lang", "en");
    localStorage.setItem("flacflow.groupByAlbum", "false");
  });
  await page.goto("/#/");
  await page.getByRole("tab", { name: "All tracks" }).click();
  await page.getByTestId("columns-button").click();
  for (const name of ["Workspace album", "ALBUM"]) {
    await expect(page.getByRole("checkbox", { name, exact: true })).toBeChecked();
  }
  await page.keyboard.press("Escape");
  const grid = page.getByTestId("track-grid");
  await expect(grid.locator('[data-col-head="_album"]')).toContainText("Workspace album");
  await expect(grid.locator('[data-col-head="tag:ALBUM"]')).toContainText("ALBUM");
  const row = grid.getByRole("row").nth(1);
  await expect(row).toContainText("Spectrum");
  await expect(row).toContainText("Single-track title");
});

test("Columns supports drag, keyboard cancel and drop without toggling hidden columns", async ({ api, page }) => {
  await api.openWorkspace("Acquisti/HDtracks/Aria Nova - Spectrum");
  const [album] = await api.albums();
  await page.goto("/#/album/" + album!.id);
  const open = page.getByTestId("columns-button");
  await open.click();
  const rows = page.locator("[data-column-id]");
  const order = () => rows.evaluateAll(nodes => nodes.map(n => n.getAttribute("data-column-id")));
  const before = await order();
  const cover = page.getByRole("button", { name: "Sposta la colonna Copertina" });
  const hidden = page.locator('[data-column-id="_integrity"] input');
  await expect(hidden).not.toBeChecked();
  const target = (await rows.nth(2).getByRole("button").boundingBox())!;
  await cover.hover();
  await page.mouse.down();
  await page.mouse.move(target.x + target.width / 2, target.y + target.height / 2, { steps: 10 });
  await page.mouse.up();
  const moved = [before[1], before[2], before[0], ...before.slice(3)];
  await expect.poll(order).toEqual(moved);
  await expect(hidden).not.toBeChecked();
  await cover.focus();
  for (const finish of ["Escape", "Space"]) {
    await page.keyboard.press("Space", { delay: 75 });
    await expect(cover).toHaveAttribute("aria-pressed", "true");
    await expect(page.getByText("Copertina, posizione 3 di " + before.length, { exact: true })).toHaveCount(1);
    await page.keyboard.press("ArrowUp");
    await expect(page.getByText("Copertina, posizione 2 di " + before.length, { exact: true })).toHaveCount(1);
    await page.keyboard.press(finish, { delay: 75 });
    await expect(cover).not.toHaveAttribute("aria-pressed", "true");
    await expect(cover).toBeFocused();
    await expect.poll(order).toEqual(finish === "Escape" ? moved : [before[1], before[0], ...before.slice(2)]);
  }
  await page.keyboard.press("Escape");
  await expect(rows).toHaveCount(0);
  await page.reload();
  await open.click();
  await expect.poll(order).toEqual([before[1], before[0], ...before.slice(2)]);
  await expect(hidden).not.toBeChecked();
});

test.describe("touch", () => {
  test.use({ hasTouch: true, viewport: { width: 390, height: 640 } });
  test("the column grip scrolls a long menu and moves the row on release", async ({ api, page }) => {
    await api.openWorkspace("Acquisti/HDtracks/Aria Nova - Spectrum");
    const [album] = await api.albums();
    await page.addInitScript(() => localStorage.setItem("flacflow.grid.layout.album", JSON.stringify({
      order: [], hidden: [], custom: Array.from({ length: 20 }, (_, i) => "PERSONAL" + i),
    })));
    await page.goto("/#/album/" + album!.id);
    await page.getByTestId("columns-button").tap();
    const menu = page.getByRole("menu", { name: "Colonne" });
    const grip = menu.getByRole("button", { name: "Sposta la colonna Copertina" });
    await expect(grip).toBeVisible();
    const box = (await grip.boundingBox())!;
    const bounds = (await menu.boundingBox())!;
    const cdp = await page.context().newCDPSession(page);
    const x = box.x + box.width / 2, y = box.y + box.height / 2;
    await cdp.send("Input.dispatchTouchEvent", { type: "touchStart", touchPoints: [{ x, y }] });
    for (const next of [y + 10, y + 50, bounds.y + bounds.height - 16]) {
      await cdp.send("Input.dispatchTouchEvent", { type: "touchMove", touchPoints: [{ x, y: next }] });
    }
    await expect.poll(() => menu.evaluate(el => el.scrollTop)).toBeGreaterThan(30);
    await cdp.send("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] });
    await expect(menu.locator("[data-column-id]").first()).toHaveAttribute("data-column-id", "_file");
    await expect(menu.getByRole("checkbox", { name: "Copertina", exact: true })).toBeChecked();
  });
});
