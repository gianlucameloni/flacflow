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
