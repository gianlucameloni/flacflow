import { expect, test } from "./fixtures";

test("Italian command palette opens from the header and keyboard and restores focus", async ({ page }) => {
  await page.goto("/#/");
  const button = page.getByRole("button", { name: "Tavolozza dei comandi" });
  await button.click();
  const palette = page.getByTestId("command-menu");
  const search = palette.getByRole("combobox", { name: "Cerca comandi" });
  await expect(search).toBeFocused();
  await expect(palette.getByRole("option", { name: "Annulla modifica" })).toHaveCount(0);
  await search.fill("xyz");
  await expect(palette.getByRole("status")).toHaveText("Nessun comando corrispondente");
  await search.press("Escape");
  await expect(palette).toBeHidden();
  await expect(button).toBeFocused();

  await page.keyboard.press("Control+k");
  await expect(search).toHaveValue("");
  await search.press("ArrowDown");
  await expect(palette.getByRole("option", { name: "Libreria", exact: true })).toHaveAttribute("aria-selected", "true");
  await search.press("ArrowDown");
  await expect(palette.getByRole("option", { name: "Impostazioni", exact: true })).toHaveAttribute("aria-selected", "true");
  await search.press("Enter");
  await expect(page).toHaveURL(/#\/settings$/);

  await page.getByTestId("shortcuts-button").click();
  await page.keyboard.press("Meta+k");
  await expect(page.getByTestId("shortcut-sheet")).toBeVisible();
  await expect(palette).toBeHidden();
});

test("English command palette activates the filter on the current grid", async ({ page, api }) => {
  await page.addInitScript(() => localStorage.setItem("flacflow.lang", "en"));
  await api.openWorkspace("Acquisti/HDtracks/Aria Nova - Spectrum");
  const [album] = await api.albums();
  if (!album) throw new Error("Missing sample album");
  await page.goto(`/#/album/${album.id}`);
  const filter = page.locator("[data-filter-input]");
  await expect(filter).toBeVisible();
  await page.keyboard.press("Meta+k");
  const palette = page.getByTestId("command-menu");
  const search = palette.getByRole("combobox", { name: "Search commands" });
  await search.fill("filter");
  await expect(palette.getByRole("option")).toHaveText("Go to the filter");
  await search.press("Enter");
  await expect(filter).toBeFocused();
});
