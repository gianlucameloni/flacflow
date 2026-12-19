import type { Page } from "@playwright/test";
import { type Api, expect, test } from "./fixtures";

async function openAlbumPage(page: Page, api: Api) {
  await api.openWorkspace("Acquisti/2026-12 OTOTOY");
  const [album] = await api.albums();
  await page.goto(`/#/album/${album!.id}`);
  await expect(page.getByTestId("track-grid")).toBeVisible();
  return album!;
}

test("editing screens, block A: editable headers, modified marker, hint bar, panel open by default", async ({ page, api }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await openAlbumPage(page, api);

  // ✎ in the header of editable (tag) columns only
  const titleHead = page.locator('[data-col-head="tag:TITLE"]');
  await expect(titleHead.getByTestId("edit-mark")).toHaveCount(1);
  await expect(page.locator('[data-col-head="_cover"] [data-testid="edit-mark"]')).toHaveCount(0);

  // the panel is open by default at >= 1280 px (inline), with its text label
  await expect(page.getByTestId("side-aside")).toBeVisible();
  await expect(page.getByTestId("panel-toggle")).toHaveText("Modifica");

  // the legend only shows once something is modified
  await expect(page.getByTestId("changed-legend")).toHaveCount(0);
  const cell = page.locator('[data-cell$=":tag:TITLE"]').first();
  await cell.dblclick();
  await page.getByTestId("cell-editor").fill("Opening (UX edit)");
  await page.getByTestId("cell-editor").press("Enter");

  // modified: left border on the cell + "Dal file: <original>" tooltip (no filled chip)
  await expect(cell).toHaveAttribute("data-cell-modified", "1");
  const marker = await cell.evaluate(el => getComputedStyle(el).boxShadow);
  expect(marker).toContain("3px 0px 0px 0px inset");
  await expect(cell.locator('[data-modified="1"]')).toHaveAttribute("title", "Dal file: Opening");
  await expect(cell.locator('[data-modified="1"]')).not.toHaveClass(/bg-indigo/);
  // editing selects the row (selection bar); the legend lives in the normal row, so deselect first
  await page.keyboard.press("Escape");
  const legend = page.getByTestId("changed-legend");
  await expect(legend).toHaveText("1 modificati");
  const swatch = await legend.locator("[aria-hidden]").evaluate(el => getComputedStyle(el).backgroundColor);
  expect(marker).toContain(swatch);

  // the hint bar: dismiss persists across reloads, "Come si modifica" in Advanced tools brings it back
  const hint = page.getByTestId("edit-hint");
  await expect(hint).toContainText("Doppio clic su una cella");
  await page.getByTestId("edit-hint-dismiss").click();
  await expect(hint).toHaveCount(0);
  await page.reload();
  await expect(page.getByTestId("track-grid")).toBeVisible();
  await expect(hint).toHaveCount(0);
  await page.getByTestId("more-button").click();
  await page.getByTestId("advanced-help").click();
  await page.getByRole("menuitem", { name: "Come si modifica" }).click();
  await expect(hint).toBeVisible();
});

test("editing screens, block A: below 1280 px the panel stays a drawer", async ({ page, api }) => {
  await page.setViewportSize({ width: 1100, height: 800 });
  await openAlbumPage(page, api);
  await expect(page.getByTestId("side-aside")).toHaveCount(0);
  await expect(page.getByTestId("side-drawer")).toHaveCount(0);
});

test("editing screens, block A: selection bar, Esc, menus, keyboard", async ({ page, api }) => {
  await openAlbumPage(page, api);
  const bar = page.getByTestId("action-bar");

  // nothing selected: no count / deselect or quick transform
  await expect(bar.getByTestId("selection-count")).toHaveCount(0);
  await expect(bar.getByTestId("deselect")).toHaveCount(0);
  const heightIdle = (await bar.boundingBox())!.height;

  await expect(bar.getByTestId("tools-button")).toHaveCount(0);
  await page.getByTestId("more-button").press("Enter");
  await expect(page.getByTestId("advanced-tags")).toBeFocused();
  await page.keyboard.press("Enter");
  for (const name of ["Rinumera tracce…", "Tag da nome file…", "Maiuscole/minuscole…", "Calcola totali…", "Trova e sostituisci…", "Imposta un valore…"])
    await expect(page.getByRole("menuitem", { name })).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("menu")).toHaveCount(0);

  await expect(page.getByTestId("more-button")).toBeFocused();
  await page.getByTestId("more-button").click();
  await expect(page.getByRole("menuitem", { name: "Cerca i testi…" })).toBeVisible();
  for (const [section, entries] of [
    ["check", ["Avvia verifica integrità", "Avvia analisi spettrale"]],
    ["structure", ["Unisci album…", "Sposta tracce…"]],
    ["help", ["Apri il pannello alla selezione", "Come si modifica", "Scorciatoie da tastiera"]],
  ] as const) {
    await page.getByTestId("advanced-" + section).click();
    for (const name of entries) await expect(page.getByRole("menuitem", { name })).toBeVisible();
    await page.getByTestId("advanced-back").click();
  }
  await page.keyboard.press("Escape");
  await expect(page.getByRole("menu")).toHaveCount(0);

  // select two rows: the left part of the same row becomes the selection bar
  const checks = page.locator("[data-row-id] input[type=checkbox]");
  await checks.nth(0).check();
  await checks.nth(1).check();
  await expect(bar.getByTestId("selection-count")).toHaveText("2 tracce selezionate");
  await expect(bar.getByTestId("selection-edit")).toContainText("Modifica nel pannello");
  await expect(bar.getByTestId("selection-move")).toContainText("Sposta in un altro album…");
  await expect(bar.getByTestId("selection-rules")).toContainText("Applica regole a 2");
  await expect(bar.getByTestId("tools-button")).toBeVisible();
  await expect(bar.getByTestId("columns-button")).toBeVisible();
  await expect(bar.getByTestId("panel-toggle")).toBeVisible();
  expect(Math.abs((await bar.boundingBox())!.height - heightIdle)).toBeLessThan(2);

  // Esc deselects
  await page.keyboard.press("Escape");
  await expect(bar.getByTestId("selection-count")).toHaveCount(0);

  // ✕ deselects too
  await checks.nth(0).check();
  await expect(bar.getByTestId("selection-count")).toHaveText("1 traccia selezionata");
  await bar.getByTestId("deselect").click();
  await expect(bar.getByTestId("selection-count")).toHaveCount(0);

  // "Applica regole a n" runs the rules on the selection
  await checks.nth(0).check();
  const previewReq = page.waitForRequest((r) => r.url().includes("/api/pipeline/preview") && r.method() === "POST");
  await bar.getByTestId("selection-rules").click();
  const body = (await previewReq).postDataJSON() as { track_ids?: number[] };
  expect(body.track_ids).toHaveLength(1);
  await page.keyboard.press("Escape");
  await expect(page.locator("dialog[open]")).toHaveCount(0);
  await bar.getByTestId("deselect").click();

  // "/" focuses the filter; "E" the first field of the panel (a track must be selected for the panel to have fields)
  await page.locator("body").click({ position: { x: 5, y: 5 } });
  await page.keyboard.press("/");
  await expect(page.locator("[data-filter-input]")).toBeFocused();
  await page.locator("[data-filter-input]").blur();
  await checks.nth(0).check();
  await page.keyboard.press("e");
  await expect(page.locator('[data-testid^="field-"] input, [data-testid^="field-"] textarea').first()).toBeFocused();

  // both are on the shortcut sheet
  await page.locator("body").click({ position: { x: 5, y: 5 } });
  await page.keyboard.press("?");
  const sheet = page.getByTestId("shortcut-sheet");
  await expect(sheet).toContainText("Vai al filtro");
  await expect(sheet).toContainText("Modifica il primo campo del pannello");
});

test("editing screens, block A: 'Applica regole…' and 'Vai all'export' at page level on the album page", async ({ page, api }) => {
  await openAlbumPage(page, api);
  const bar = page.getByTestId("action-bar");
  await expect(page.getByTestId("normalize-album")).toBeVisible();
  await expect(bar.getByTestId("run-pipeline")).toHaveCount(0);
  await expect(bar.getByTestId("go-export")).toHaveCount(0);
  await page.getByTestId("album-guide-options").click();
  await page.getByTestId("album-rules-only").click();
  await expect(page.getByRole("dialog").getByRole("heading", { name: /^Applica regole — / })).toBeVisible();
});

test("the side drawer starts below the header, also when a job bar makes the header taller", async ({ page, api }) => {
  await page.setViewportSize({ width: 1100, height: 800 });
  await openAlbumPage(page, api);
  await page.getByTestId("track-grid").getByRole("checkbox").nth(1).check();
  await page.getByRole("button", { name: /Modifica nel pannello/ }).click();
  const drawer = page.getByTestId("side-drawer");
  await expect(drawer).toBeVisible();
  const headerBottom = async () => (await page.locator("header").first().boundingBox())!.y + (await page.locator("header").first().boundingBox())!.height;
  expect(Math.abs((await drawer.boundingBox())!.y - (await headerBottom()))).toBeLessThanOrEqual(1);
  // a job bar appears under the nav: the header grows and the drawer (with its Close button) must follow
  await page.locator("header").first().evaluate((h) => {
    const bar = document.createElement("div");
    bar.style.height = "44px";
    bar.dataset.testid = "fake-job-bar";
    h.appendChild(bar);
  });
  await expect.poll(async () => Math.abs((await drawer.boundingBox())!.y - (await headerBottom()))).toBeLessThanOrEqual(1);
  await expect(page.getByRole("button", { name: "Chiudi" }).last()).toBeVisible();
});
